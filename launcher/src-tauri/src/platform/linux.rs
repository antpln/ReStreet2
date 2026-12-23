//! Linux (x86_64 and arm64): XDG data folder, xdg-open; `restreet setup` downloads the compiler (Zig) and SDL2.
//!
//! Package layout (filled by `launcher/scripts/make_linux.sh`, Tauri's `resources` in `tauri.linux.conf.json`):
//!   <resources>/restreet/   the pinned `restreet` release (git archive)
//!   <resources>/python/     python-build-standalone with numpy, Pillow, cmake, ninja
//! `<resources>` is `/usr/lib/ReStreet` for the .deb and its copy inside the AppImage.
//!
//! Nothing comes from the distribution's packages: RESTREET_TOOLCHAIN=own makes `restreet setup` download Zig's clang++,
//! SDL2 and wgpu-native into the data folder (tools/toolchain.py), as on Windows. While developing, the repository
//! checkout this launcher sits in (or RESTREET_SOURCE) and a system Python (or RESTREET_PYTHON) are used instead.

use super::unix::{output, spawn_detached};
use super::{Host, HostInfo, Restreet};
use std::path::{Path, PathBuf};
use std::process::Command;

/// Folders a desktop session may leave off PATH.
const SYSTEM_PATH: &str = "/usr/local/bin:/usr/bin:/bin";

/// What the AppImage runtime (and Tauri's GTK hook) put in the environment for the launcher itself: never for
/// cmake, the compiler or the game, which use the system's own libraries.
const APPIMAGE_VARS: &[&str] = &[
    "LD_LIBRARY_PATH",
    "LD_PRELOAD",
    "GDK_PIXBUF_MODULE_FILE",
    "GDK_PIXBUF_MODULEDIR",
    "GIO_EXTRA_MODULES",
    "GIO_MODULE_DIR",
    "GSETTINGS_SCHEMA_DIR",
    "GST_PLUGIN_SYSTEM_PATH",
    "GST_PLUGIN_SYSTEM_PATH_1_0",
    "GTK_DATA_PREFIX",
    "GTK_EXE_PREFIX",
    "GTK_IM_MODULE_FILE",
    "GTK_PATH",
    "GTK_THEME",
    "PYTHONHOME",
    "PYTHONPATH",
    "QT_PLUGIN_PATH",
    "XDG_DATA_DIRS",
];

/// Only while developing without the bundled Python: what that Python lacks (the packaged launcher brings everything).
pub const INSTALL_HINT: &str = "The launcher downloads the compiler and libraries itself. Running it from a checkout, the Python it uses \
needs numpy, Pillow, cmake and ninja: python3 -m pip install numpy pillow cmake ninja";

pub struct Linux {
    resources: Option<PathBuf>,
    home: PathBuf,
}

impl Linux {
    pub fn new(resources: Option<PathBuf>) -> Self {
        let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/tmp"));
        Linux { resources, home }
    }

    fn bundled(&self) -> Option<(PathBuf, PathBuf)> {
        let r = self.resources.as_ref()?;
        let source = r.join("restreet");
        let python = r.join("python/bin/python3");
        (source.join("restreet").is_file() && python.is_file()).then_some((source, python))
    }

    fn dev(&self) -> Result<(PathBuf, PathBuf), String> {
        let launcher = super::dev_launcher_dir();
        let source = super::dev_source()?;
        let candidates = [
            std::env::var_os("RESTREET_PYTHON").map(PathBuf::from),
            Some(launcher.join("resources/python/bin/python3")),
            Some(source.join(".venv/bin/python3")),
            super::which(&["python3"]),
            Some(PathBuf::from("/usr/bin/python3")),
        ];
        let python = candidates
            .into_iter()
            .flatten()
            .find(|p| p.is_file())
            .ok_or_else(|| "No Python 3 found: install python3 (or set RESTREET_PYTHON while developing).".to_string())?;
        Ok((source, python))
    }

    /// The system's own value of a variable the AppImage runtime replaced (it keeps the original as APPIMAGE_ORIGINAL_*
    /// or the type-2 runtime's `<NAME>_ORIG`), when there was one.
    fn original(name: &str) -> Option<String> {
        [format!("APPIMAGE_ORIGINAL_{name}"), format!("{name}_ORIG")]
            .iter()
            .find_map(|k| std::env::var(k).ok())
            .filter(|v| !v.is_empty())
    }
}

/// `NAME="value"` lines of /etc/os-release.
fn os_release(key: &str) -> Option<String> {
    let text = std::fs::read_to_string("/etc/os-release").or_else(|_| std::fs::read_to_string("/usr/lib/os-release")).ok()?;
    text.lines()
        .find_map(|l| l.strip_prefix(key)?.strip_prefix('='))
        .map(|v| v.trim().trim_matches('"').to_string())
}

fn cpu_name() -> String {
    std::fs::read_to_string("/proc/cpuinfo")
        .ok()
        .and_then(|t| t.lines().find(|l| l.starts_with("model name")).and_then(|l| l.split_once(':')).map(|(_, v)| v.trim().to_string()))
        .unwrap_or_default()
}

impl Host for Linux {
    fn data_dir(&self) -> PathBuf {
        if let Some(d) = std::env::var_os("RESTREET_DATA") {
            return PathBuf::from(d);
        }
        // the same folder `./restreet` uses from a terminal (tools/paths.py), so both see one disc, card and mods
        if let Some(d) = std::env::var_os("RESTREET_HOME") {
            return PathBuf::from(d);
        }
        self.home.join(".local/share/restreet")
    }

    fn restreet(&self) -> Result<Restreet, String> {
        let (source, python, bundled) = match self.bundled() {
            Some((s, p)) => (s, p, true),
            None => {
                let (s, p) = self.dev()?;
                (s, p, false)
            }
        };
        let python_bin = python.parent().map(Path::to_path_buf).unwrap_or_default();
        let inherited = std::env::var("PATH").unwrap_or_default();
        // the bundled Python's bin/ (cmake, ninja) first, then the player's own PATH (their clang++, sdl2-config)
        let path = format!("{}:{inherited}:{SYSTEM_PATH}", python_bin.display());
        let mut env = vec![
            ("RESTREET_DATA".to_string(), self.data_dir().display().to_string()),
            ("PATH".to_string(), path),
            ("PYTHONUNBUFFERED".to_string(), "1".to_string()),
            ("PYTHONIOENCODING".to_string(), "utf-8".to_string()),
            // the compiler, SDL2 and wgpu-native downloaded by setup, whatever the distribution has (tools/toolchain.py)
            ("RESTREET_TOOLCHAIN".to_string(), "own".to_string()),
        ];
        if bundled {
            // the package stays as installed: no .pyc next to the bundled sources, no packages of the player's own Python
            env.push(("PYTHONDONTWRITEBYTECODE".to_string(), "1".to_string()));
            env.push(("PYTHONNOUSERSITE".to_string(), "1".to_string()));
        }
        let mut env_remove = Vec::new();
        if std::env::var_os("APPIMAGE").is_some() || std::env::var_os("APPDIR").is_some() {
            for name in APPIMAGE_VARS {
                match Self::original(name) {
                    Some(v) => env.push((name.to_string(), v)),
                    None => env_remove.push(name.to_string()),
                }
            }
        }
        Ok(Restreet { script: source.join("restreet"), source, python, bundled, env, env_remove })
    }

    fn info(&self) -> HostInfo {
        let machine = std::env::consts::ARCH.to_string();
        let os_version = os_release("PRETTY_NAME").or_else(|| output("uname", &["-r"])).unwrap_or_default();
        HostInfo {
            os: "Linux".into(),
            os_version,
            chip: cpu_name(),
            supported: matches!(machine.as_str(), "x86_64" | "aarch64"),
            machine,
            device: "PC".into(),
            requirement: "A 64-bit PC (x86-64 or ARM64)".into(),
            compiler_fix: None,
            install_hint: self.bundled().is_none().then(|| INSTALL_HINT.into()),
        }
    }

    fn compiler_ready(&self) -> bool {
        // downloaded by `restreet setup` (tools/toolchain.py) into the data folder
        self.data_dir().join("third_party/zig-cc/bin/clang++").is_file()
    }

    fn start_compiler_install(&self) -> Result<(), String> {
        Err("The compiler is downloaded by the setup: choose your disc and start it.".into())
    }

    fn reveal(&self, path: &Path) -> Result<(), String> {
        if path.is_file() {
            // the file selected in the file manager (Files, Dolphin, Nemo, Thunar...), where it answers on D-Bus
            let uri = format!("file://{}", path.display());
            let selected = output(
                "gdbus",
                &[
                    "call",
                    "--session",
                    "--dest",
                    "org.freedesktop.FileManager1",
                    "--object-path",
                    "/org/freedesktop/FileManager1",
                    "--method",
                    "org.freedesktop.FileManager1.ShowItems",
                    &format!("['{}']", uri.replace('\'', "%27")),
                    "",
                ],
            );
            if selected.is_some() {
                return Ok(());
            }
        }
        let dir = if path.is_dir() { Some(path) } else { path.parent().filter(|d| d.is_dir()) };
        match dir {
            Some(d) => spawn_detached("xdg-open", &[&d.display().to_string()]),
            None => Err(format!("{} does not exist", path.display())),
        }
    }

    fn open_log_viewer(&self, path: &Path) -> Result<(), String> {
        spawn_detached("xdg-open", &[&path.display().to_string()])
    }

    fn open_url(&self, url: &str) -> Result<(), String> {
        if !url.starts_with("https://") {
            return Err("only https:// addresses are opened".into());
        }
        spawn_detached("xdg-open", &[url])
    }

    fn prepare_child(&self, cmd: &mut Command) {
        super::unix::prepare_child(cmd);
    }

    fn kill_tree(&self, pid: u32) {
        super::unix::kill_tree(pid);
    }

    fn kill_tree_and_wait(&self, pid: u32) {
        super::unix::kill_tree_and_wait(pid);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn appimage_variables_are_given_back_or_removed() {
        std::env::set_var("APPDIR", "/tmp/.mount_x");
        std::env::set_var("LD_LIBRARY_PATH", "/tmp/.mount_x/usr/lib");
        std::env::set_var("APPIMAGE_ORIGINAL_XDG_DATA_DIRS", "/usr/share");
        let host = Linux::new(None);
        let r = host.restreet().unwrap();
        assert!(r.env_remove.contains(&"LD_LIBRARY_PATH".to_string()));
        assert!(r.env.contains(&("XDG_DATA_DIRS".to_string(), "/usr/share".to_string())));
        std::env::remove_var("APPDIR");
        std::env::remove_var("APPIMAGE_ORIGINAL_XDG_DATA_DIRS");
        std::env::remove_var("LD_LIBRARY_PATH");
    }

    #[test]
    fn info_names_a_pc() {
        let i = Linux::new(None).info();
        assert_eq!(i.device, "PC");
        assert!(i.install_hint.unwrap().contains("pip install"));
    }
}
