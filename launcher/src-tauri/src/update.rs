//! Updates for the launcher installer from launcher-v tags.
//! The launcher never installs anything itself: it shows the release and opens its download link.

use crate::semver;
use serde::Serialize;
use serde_json::Value;
use std::cmp::Ordering;
use std::time::Duration;

const RELEASES: &str = "https://api.github.com/repos/antpln/ReStreet2/releases";
pub const RELEASES_PAGE: &str = "https://github.com/antpln/ReStreet2/releases";

#[derive(Debug, Clone, Serialize, Default)]
pub struct UpdateInfo {
    pub current: String,
    pub latest: Option<String>,
    pub newer: bool,
    /// The release page.
    pub url: String,
    /// The package of that release for this system (.dmg, AppImage/.deb, setup .exe/.msi), if it has one.
    pub download_url: Option<String>,
    pub notes: Option<String>,
}

#[cfg(test)]
/// (major, minor, patch, pre-release) from "v1.2.3", "1.2", "v1.2.3-beta.1" or "1.2.3+build". None when it is no version.
pub fn parse_version(text: &str) -> Option<(u64, u64, u64, Option<String>)> {
    let v = semver::lenient(text)?;
    Some((v.major, v.minor, v.patch, Some(v.pre.join(".")).filter(|p| !p.is_empty())))
}

/// Semantic-version order (semver.rs), tags read leniently ("v0.2.0"); a release sorts after its pre-releases.
/// None when either is no version.
pub fn compare(a: &str, b: &str) -> Option<Ordering> {
    Some(semver::cmp(&semver::lenient(a)?, &semver::lenient(b)?))
}

/// The release file for this system: kinds in order of preference, and for Linux and Windows the right processor
/// (Tauri names them ReStreet_0.2.0_amd64.AppImage, ReStreet_0.2.0_x64-setup.exe, ReStreet_0.2.0_aarch64.dmg).
pub fn pick_asset(assets: &[(String, String)], os: &str, arch: &str) -> Option<String> {
    let kinds: &[&str] = match os {
        "macos" => &[".dmg"],
        "windows" => &["-setup.exe", ".msi", ".exe"],
        "linux" => &[".appimage", ".deb"],
        _ => &[],
    };
    let ours: &[&str] = match arch {
        "x86_64" => &["x86_64", "amd64", "x64"],
        "aarch64" => &["aarch64", "arm64"],
        _ => &[],
    };
    let others: Vec<&str> = ["x86_64", "amd64", "x64", "aarch64", "arm64", "i686", "x86"]
        .into_iter()
        .filter(|a| !ours.contains(a))
        .collect();
    // a name for another processor is never ours; a name with no processor in it is
    let fits = |name: &str| {
        let words: Vec<&str> = name.split(|c: char| !c.is_ascii_alphanumeric() && c != '_').flat_map(|w| w.split('_')).collect();
        words.iter().any(|w| ours.contains(w)) || !words.iter().any(|w| others.contains(w))
    };
    kinds.iter().find_map(|kind| {
        assets.iter().find_map(|(name, link)| {
            // "x86_64" would be split at its '_' into the 32-bit "x86"
            let lower = name.to_ascii_lowercase().replace("x86_64", "amd64");
            (lower.ends_with(kind) && fits(&lower)).then(|| link.clone())
        })
    })
}

fn launcher_version(release: &Value, prereleases: bool) -> Option<&str> {
    let v = release.get("tag_name")?.as_str()?.strip_prefix("launcher-v")?;
    let parsed = semver::parse(v)?;
    let draft = release.get("draft").and_then(Value::as_bool).unwrap_or(false);
    let pre = release.get("prerelease").and_then(Value::as_bool).unwrap_or(false) || !parsed.pre.is_empty();
    (!draft && (prereleases || !pre)).then_some(v)
}

fn latest_launcher(releases: &[Value], prereleases: bool) -> Option<&Value> {
    releases.iter()
        .filter_map(|r| launcher_version(r, prereleases).map(|v| (v, r)))
        .max_by(|a, b| compare(a.0, b.0).unwrap_or(Ordering::Equal))
        .map(|(_, r)| r)
}

fn from_release(current: &str, release: &Value) -> UpdateInfo {
    let latest = release.get("tag_name").and_then(Value::as_str).map(str::to_string);
    let newer = launcher_version(release, true).and_then(|v| compare(v, current)) == Some(Ordering::Greater);
    let url = release
        .get("html_url")
        .and_then(Value::as_str)
        .filter(|u| u.starts_with("https://github.com/"))
        .unwrap_or(RELEASES_PAGE)
        .to_string();
    let assets: Vec<(String, String)> = release
        .get("assets")
        .and_then(Value::as_array)
        .map(|assets| {
            assets
                .iter()
                .filter_map(|a| {
                    let name = a.get("name").and_then(Value::as_str)?;
                    let link = a.get("browser_download_url").and_then(Value::as_str)?;
                    link.starts_with("https://github.com/").then(|| (name.to_string(), link.to_string()))
                })
                .collect()
        })
        .unwrap_or_default();
    let download_url = pick_asset(&assets, std::env::consts::OS, std::env::consts::ARCH);
    let notes = release.get("body").and_then(Value::as_str).map(|b| b.chars().take(2000).collect());
    UpdateInfo { current: current.to_string(), latest, newer, url, download_url, notes }
}

fn hex_bytes<const N: usize>(text: &str) -> Result<[u8; N], String> {
    let text = text.trim();
    if text.len() != 2 * N || !text.is_ascii() {
        return Err("Missing or malformed release key or signature".into());
    }
    let mut bytes = [0; N];
    for (i, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&text[i * 2..i * 2 + 2], 16)
            .map_err(|_| "Invalid hexadecimal release data")?;
    }
    Ok(bytes)
}

fn verify_metadata(key: &[u8], body: &[u8], signature: &[u8], tag: &str) -> Result<Value, String> {
    use ring::signature::{UnparsedPublicKey, ED25519};
    UnparsedPublicKey::new(&ED25519, key)
        .verify(body, signature)
        .map_err(|_| "Invalid launcher release signature")?;
    let manifest: Value = serde_json::from_slice(body).map_err(|e| e.to_string())?;
    if manifest["schema"] != 1 || manifest["launcher"].as_str() != Some(tag)
        || manifest["versions"]["components"]["launcher"].as_str() != tag.strip_prefix("launcher-v")
    {
        return Err("Launcher release metadata does not match the requested tag".into());
    }
    Ok(manifest)
}

// The browser handles the installer download. Only offer the official URL for a file
// whose GitHub asset digest agrees with the signed manifest for this exact tag.
fn verify_asset(release: &Value, manifest: &Value, url: &str) -> Result<(), String> {
    let asset = release["assets"].as_array().and_then(|assets| {
        assets.iter().find(|a| a["browser_download_url"].as_str() == Some(url))
    }).ok_or("Missing launcher installer")?;
    let name = asset["name"].as_str().ok_or("Missing installer name")?;
    let tag = manifest["launcher"].as_str().ok_or("Missing launcher tag")?;
    let digest = manifest["assets"][name].as_str().ok_or("Unsigned installer")?;
    hex_bytes::<32>(digest)?;
    if url != format!("{RELEASES_PAGE}/download/{tag}/{name}")
        || asset["digest"] != format!("sha256:{digest}")
    {
        return Err("Installer URL or SHA-256 disagrees with the signed release".into());
    }
    Ok(())
}

async fn verify_update(client: &reqwest::Client, release: &Value, info: &UpdateInfo) -> Result<(), String> {
    let tag = info.latest.as_deref().ok_or("Missing launcher release tag")?;
    let key = hex_bytes::<32>(include_str!("../../../release-key.pub"))?;
    let url = format!("{RELEASES_PAGE}/download/{tag}/restreet-release.json");
    let payload = |url: String| async move {
        client.get(url).send().await.map_err(|e| e.to_string())?
            .error_for_status().map_err(|e| e.to_string())?
            .bytes().await.map_err(|e| e.to_string())
    };
    let body = payload(url.clone()).await?;
    let sig = payload(format!("{url}.sig")).await?;
    let signature = hex_bytes::<64>(std::str::from_utf8(&sig).map_err(|e| e.to_string())?)?;
    let manifest = verify_metadata(&key, &body, &signature, tag)?;
    if let Some(download) = &info.download_url {
        verify_asset(release, &manifest, download)?;
    }
    Ok(())
}

pub async fn check(current: &str, prereleases: bool) -> Result<UpdateInfo, String> {
    let client = reqwest::Client::builder()
        .user_agent(concat!("ReStreet-Launcher/", env!("CARGO_PKG_VERSION")))
        .timeout(Duration::from_secs(15))
        .build()
        .map_err(|e| e.to_string())?;
    let mut best: Option<Value> = None;
    for page in 1..=20 {
        let response = client
            .get(RELEASES)
            .query(&[("per_page", 100), ("page", page)])
            .header("Accept", "application/vnd.github+json")
            .send()
            .await
            .map_err(|e| format!("Could not reach GitHub: {e}"))?;
        if response.status() == reqwest::StatusCode::NOT_FOUND {
            break;
        }
        let batch: Vec<Value> = response
            .error_for_status().map_err(|e| format!("GitHub answered: {e}"))?
            .json().await.map_err(|e| e.to_string())?;
        if let Some(release) = latest_launcher(&batch, prereleases) {
            let new = launcher_version(release, prereleases).unwrap();
            let old = best.as_ref().and_then(|r| launcher_version(r, prereleases));
            if old.map_or(true, |v| compare(new, v) == Some(Ordering::Greater)) {
                best = Some(release.clone());
            }
        }
        if batch.len() < 100 { break; }
    }
    if let Some(release) = best {
        let mut info = from_release(current, &release);
        if info.newer {
            verify_update(&client, &release, &info).await?;
            info.url = format!("{RELEASES_PAGE}/tag/{}", info.latest.as_deref().unwrap());
        }
        Ok(info)
    } else {
        Ok(UpdateInfo { current: current.to_string(), url: RELEASES_PAGE.to_string(), ..Default::default() })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn versions() {
        assert_eq!(parse_version("v1.2.3"), Some((1, 2, 3, None)));
        assert_eq!(parse_version("1.2"), Some((1, 2, 0, None)));
        assert_eq!(parse_version("v2"), Some((2, 0, 0, None)));
        assert_eq!(parse_version("v1.2.3-beta.1+abc"), Some((1, 2, 3, Some("beta.1".into()))));
        assert_eq!(parse_version("nightly"), None);
        assert_eq!(parse_version("v1.x"), None);
    }

    #[test]
    fn order() {
        use Ordering::*;
        assert_eq!(compare("v0.2.0", "0.1.9"), Some(Greater));
        assert_eq!(compare("v1.0.0", "1.0.0"), Some(Equal));
        assert_eq!(compare("1.0.0", "1.0.0-rc.1"), Some(Greater));
        assert_eq!(compare("1.0.0-rc.2", "1.0.0-rc.10"), Some(Less));
        assert_eq!(compare("1.0.0-alpha", "1.0.0-alpha.1"), Some(Less));
        assert_eq!(compare("1.10.0", "1.9.9"), Some(Greater));
        assert_eq!(compare("latest", "1.0.0"), None);
    }

    #[test]
    fn asset_for_each_system() {
        let a: Vec<(String, String)> = [
            "ReStreet_0.2.0_aarch64.dmg",
            "ReStreet_0.2.0_amd64.AppImage",
            "ReStreet_0.2.0_aarch64.AppImage",
            "ReStreet_0.2.0_amd64.deb",
            "ReStreet_0.2.0_x64-setup.exe",
            "ReStreet_0.2.0_x64_en-US.msi",
        ]
        .iter()
        .map(|n| (n.to_string(), format!("https://github.com/r/{n}")))
        .collect();
        let pick = |os, arch| pick_asset(&a, os, arch).map(|l| l.rsplit('/').next().unwrap().to_string());
        assert_eq!(pick("macos", "aarch64").as_deref(), Some("ReStreet_0.2.0_aarch64.dmg"));
        assert_eq!(pick("linux", "x86_64").as_deref(), Some("ReStreet_0.2.0_amd64.AppImage"));
        assert_eq!(pick("linux", "aarch64").as_deref(), Some("ReStreet_0.2.0_aarch64.AppImage"));
        assert_eq!(pick("windows", "x86_64").as_deref(), Some("ReStreet_0.2.0_x64-setup.exe"));
        assert_eq!(pick("windows", "aarch64"), None);
        let named = [("ReStreet-0.2.0-x86_64.AppImage".to_string(), "l".to_string())];
        assert_eq!(pick_asset(&named, "linux", "x86_64").as_deref(), Some("l"));
        assert_eq!(pick_asset(&named, "linux", "aarch64"), None);
        assert_eq!(pick("freebsd", "x86_64"), None);
    }

    #[test]
    fn launcher_channels_ignore_runtime_releases_and_drafts() {
        let batch = vec![
            json!({"tag_name": "v5.0.0"}),
            json!({"tag_name": "launcher-v0.5.0", "draft": true}),
            json!({"tag_name": "launcher-v0.4.0-beta.1", "prerelease": true}),
            json!({"tag_name": "launcher-v0.3.2"}),
            json!({"tag_name": "launcher-v0.3.10"}),
        ];
        for (prereleases, expected) in [(false, "0.3.10"), (true, "0.4.0-beta.1")] {
            let release = latest_launcher(&batch, prereleases).unwrap();
            assert_eq!(launcher_version(release, prereleases), Some(expected));
        }
    }

    #[test]
    fn signatures_bind_tag_and_installer() {
        use ring::signature::{Ed25519KeyPair, KeyPair};
        let rng = ring::rand::SystemRandom::new();
        let key = Ed25519KeyPair::from_pkcs8(Ed25519KeyPair::generate_pkcs8(&rng).unwrap().as_ref()).unwrap();
        let tag = "launcher-v0.1.0";
        let url = format!("{RELEASES_PAGE}/download/{tag}/setup.exe");
        let body = serde_json::to_vec(&json!({
            "schema": 1, "launcher": tag, "versions": {"components": {"launcher": "0.1.0"}},
            "assets": {"setup.exe": "a".repeat(64)}
        })).unwrap();
        let sig = key.sign(&body);
        let verify = |data: &[u8], name: &str| verify_metadata(key.public_key().as_ref(), data, sig.as_ref(), name);
        let manifest = verify(&body, tag).unwrap();
        assert!(verify(b"{}", tag).is_err());
        assert!(verify(&body, "launcher-v2.0.0").is_err());
        let mut release = json!({"assets": [{"name": "setup.exe", "browser_download_url": url,
            "digest": format!("sha256:{}", "a".repeat(64))}]});
        verify_asset(&release, &manifest, &url).unwrap();
        release["assets"][0]["digest"] = json!("sha256:bad");
        assert!(verify_asset(&release, &manifest, &url).is_err());
        assert!(hex_bytes::<32>("UNCONFIGURED").is_err());
    }

    #[test]
    fn release_json() {
        let r = json!({
            "tag_name": "launcher-v0.2.0", "html_url": "https://github.com/antpln/ReStreet2/releases/tag/launcher-v0.2.0", "body": "notes",
            "assets": [{"name": "src.zip", "browser_download_url": "https://github.com/x/src.zip"},
                       {"name": "ReStreet-0.2.0.dmg", "browser_download_url": "https://github.com/antpln/ReStreet2/releases/download/v0.2.0/ReStreet-0.2.0.dmg"}]
        });
        let u = from_release("0.1.0", &r);
        assert!(u.newer);
        assert_eq!(u.latest.as_deref(), Some("launcher-v0.2.0"));
        if cfg!(target_os = "macos") {
            assert!(u.download_url.unwrap().ends_with(".dmg"));
        }
        assert!(!from_release("0.2.0", &r).newer);
        assert_eq!(from_release("0.1.0", &json!({"html_url": "http://evil"})).url, RELEASES_PAGE);
    }
}
