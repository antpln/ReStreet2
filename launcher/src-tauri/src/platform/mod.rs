//! The only part of the launcher that knows about the operating system.
//!
//! Screens (`commands.rs`) and the protocol runner (`protocol.rs`) talk to the [`Host`] trait and the plain
//! structs below. One file per system: `macos.rs` (bundle layout, `xcode-select`, Finder, `sysctl`),
//! `linux.rs` (XDG data folder, the distribution's compiler and SDL2, xdg-open) and `windows.rs` (%LOCALAPPDATA%,
//! Explorer, process trees; `restreet setup` downloads the compiler there). `unix.rs` holds what macOS and Linux share.

use serde::Serialize;
use std::path::{Path, PathBuf};

#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "macos")]
mod macos;
#[cfg(unix)]
mod unix;
#[cfg(windows)]
mod windows;

/// How to run the `restreet` command: `<python> <script> <args...>` with `env` added.
#[derive(Debug, Clone, Serialize)]
pub struct Restreet {
    /// The Python interpreter (the bundled one in the resource folder, or a system one while developing).
    pub python: PathBuf,
    /// The `restreet` script.
    pub script: PathBuf,
    /// The folder holding the `restreet` source (contains `game/mods.json`).
    pub source: PathBuf,
    /// True when both come from inside the app bundle.
    pub bundled: bool,
    /// Environment the child gets on top of the launcher's own (RESTREET_DATA, PATH, SDL2 paths, ...).
    pub env: Vec<(String, String)>,
    /// Variables of the launcher's own environment the child must not get (an AppImage's library paths, say).
    pub env_remove: Vec<String>,
}

/// What diagnostics and the system check show about the machine.
#[derive(Debug, Clone, Serialize, Default)]
pub struct HostInfo {
    pub os: String,
    pub os_version: String,
    pub chip: String,
    pub machine: String,
    /// False on a machine the game is not built for (an Intel Mac or Rosetta, a 32-bit or ARM Windows PC).
    pub supported: bool,
    /// What the screens call this computer: "Mac" or "PC".
    pub device: String,
    /// The line of the system check that `supported` answers ("A Mac with Apple Silicon (M1 or newer)").
    pub requirement: String,
    /// The compiler check the launcher makes itself, with the Fix button's action ("xcode-select"), when this system has one.
    pub compiler_fix: Option<(String, String)>,
    /// How to get what the system check finds missing, shown under the check when something is (Linux: the package commands).
    pub install_hint: Option<String>,
}

pub trait Host: Send + Sync {
    /// Where the player's files live (disc, card, mods, build, logs). Passed to `restreet` as RESTREET_DATA.
    fn data_dir(&self) -> PathBuf;
    /// How to run the `restreet` command, or a sentence saying what is missing.
    fn restreet(&self) -> Result<Restreet, String>;
    fn info(&self) -> HostInfo;
    /// A C/C++ compiler is installed (on macOS: the Command Line Tools or Xcode).
    fn compiler_ready(&self) -> bool;
    /// Opens the system's own compiler installer; returns at once. Poll [`Host::compiler_ready`] afterwards.
    fn start_compiler_install(&self) -> Result<(), String>;
    /// Shows the file selected in the file manager.
    fn reveal(&self, path: &Path) -> Result<(), String>;
    /// Opens a log in the system's log viewer.
    fn open_log_viewer(&self, path: &Path) -> Result<(), String>;
    /// Opens an https:// address in the default browser.
    fn open_url(&self, url: &str) -> Result<(), String>;
    /// Called on every child before it starts: its own process group, so [`Host::kill_tree`] also stops
    /// what it started (cmake, ninja, the game).
    fn prepare_child(&self, cmd: &mut std::process::Command);
    /// Stops a child started with [`Host::prepare_child`] and everything it started.
    fn kill_tree(&self, pid: u32);
    /// [`Host::kill_tree`], back only once they are gone: for when the launcher itself is about to end.
    fn kill_tree_and_wait(&self, pid: u32) {
        self.kill_tree(pid);
    }
}

/// The host for this computer. `resource_dir` is the app's resource folder (`Contents/Resources` in the macOS bundle,
/// the folder of the .exe on Windows, `/usr/lib/ReStreet` or the AppImage's copy of it on Linux), or `None`/a folder
/// without the bundled files while developing.
pub fn native(resource_dir: Option<PathBuf>) -> Box<dyn Host> {
    #[cfg(target_os = "macos")]
    return Box::new(macos::MacOs::new(resource_dir));
    #[cfg(target_os = "linux")]
    return Box::new(linux::Linux::new(resource_dir));
    #[cfg(windows)]
    return Box::new(windows::Windows::new(resource_dir));
    #[cfg(not(any(target_os = "macos", target_os = "linux", windows)))]
    {
        let _ = resource_dir;
        Box::new(unsupported::Unsupported)
    }
}

/// The `restreet` checkout while developing: RESTREET_SOURCE, else the repository this launcher sits in.
pub(crate) fn dev_source() -> Result<PathBuf, String> {
    let source = std::env::var_os("RESTREET_SOURCE").map(PathBuf::from).unwrap_or_else(|| dev_launcher_dir().join(".."));
    let source = dunce(source.canonicalize().unwrap_or(source));
    if source.join("restreet").is_file() {
        Ok(source)
    } else {
        Err(format!("The ReStreet files are missing from this app (looked in {}). Download the launcher again.", source.display()))
    }
}

/// The launcher folder of the repository (`launcher/`), known at compile time; used only while developing.
pub(crate) fn dev_launcher_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..")
}

/// Windows' canonical paths start with `\\?\`, which Python and cmake take badly; the plain form when there is one.
pub(crate) fn dunce(p: PathBuf) -> PathBuf {
    let s = p.display().to_string();
    match s.strip_prefix(r"\\?\") {
        Some(rest) if !rest.starts_with("UNC") => PathBuf::from(rest),
        _ => p,
    }
}

/// The first of `names` found in a folder of PATH.
#[cfg(not(target_os = "macos"))]
pub(crate) fn which(names: &[&str]) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path).flat_map(|d| names.iter().map(move |n| d.join(n))).find(|p| p.is_file())
}

#[cfg(not(any(target_os = "macos", target_os = "linux", windows)))]
mod unsupported {
    //! Keeps the crate compiling on other systems. Not a supported launcher.
    use super::*;

    pub struct Unsupported;

    const NO: &str = "This launcher runs on macOS, Linux and Windows.";

    impl Host for Unsupported {
        fn data_dir(&self) -> PathBuf {
            std::env::var_os("RESTREET_DATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir)
        }
        fn restreet(&self) -> Result<Restreet, String> {
            Err(NO.into())
        }
        fn info(&self) -> HostInfo {
            HostInfo { os: std::env::consts::OS.into(), machine: std::env::consts::ARCH.into(), device: "computer".into(), requirement: NO.into(), ..Default::default() }
        }
        fn compiler_ready(&self) -> bool {
            false
        }
        fn start_compiler_install(&self) -> Result<(), String> {
            Err(NO.into())
        }
        fn reveal(&self, _: &Path) -> Result<(), String> {
            Err(NO.into())
        }
        fn open_log_viewer(&self, _: &Path) -> Result<(), String> {
            Err(NO.into())
        }
        fn open_url(&self, _: &str) -> Result<(), String> {
            Err(NO.into())
        }
        fn prepare_child(&self, _: &mut std::process::Command) {}
        fn kill_tree(&self, _: u32) {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dunce_drops_the_verbatim_prefix() {
        assert_eq!(dunce(PathBuf::from(r"\\?\C:\x\y")), PathBuf::from(r"C:\x\y"));
        assert_eq!(dunce(PathBuf::from(r"\\?\UNC\srv\x")), PathBuf::from(r"\\?\UNC\srv\x"));
        assert_eq!(dunce(PathBuf::from("/usr/lib")), PathBuf::from("/usr/lib"));
    }

    #[test]
    fn the_dev_checkout_is_found() {
        assert!(dev_source().unwrap().join("restreet").is_file());
    }
}
