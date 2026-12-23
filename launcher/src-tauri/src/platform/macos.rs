//! macOS (Apple Silicon): app bundle layout, data folder, Command Line Tools, Finder, chip and version.
//!
//! Bundle layout (filled by `launcher/scripts/make_dmg.sh`):
//!   ReStreet.app/Contents/Resources/restreet/        the pinned `restreet` release (git archive)
//!   ReStreet.app/Contents/Resources/python/          python-build-standalone with numpy, Pillow, cmake, ninja
//!   ReStreet.app/Contents/Resources/sdl2/            SDL2.framework (headers, CMake config, library)
//!
//! While developing (`tauri dev`), the resource folder has none of these, so the repository checkout this
//! launcher sits in (or RESTREET_SOURCE) and a system Python (or RESTREET_PYTHON) are used instead.

use super::unix::{output, run_quiet};
use super::{Host, HostInfo, Restreet};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// PATH for the child when everything comes from the bundle: a GUI app gets almost nothing from the shell.
const SYSTEM_PATH: &str = "/usr/bin:/bin:/usr/sbin:/sbin";
/// Extra places a developer's tools may live (Homebrew on Apple Silicon and Intel).
const DEV_PATH: &str = "/opt/homebrew/bin:/usr/local/bin";

pub struct MacOs {
    resources: Option<PathBuf>,
    home: PathBuf,
}

impl MacOs {
    pub fn new(resources: Option<PathBuf>) -> Self {
        let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/tmp"));
        MacOs { resources, home }
    }

    fn bundled(&self) -> Option<(PathBuf, PathBuf, PathBuf)> {
        let r = self.resources.as_ref()?;
        let source = r.join("restreet");
        let python = r.join("python/bin/python3");
        (source.join("restreet").is_file() && python.is_file()).then(|| (source, python, r.join("sdl2")))
    }

    fn dev(&self) -> Result<(PathBuf, PathBuf, PathBuf), String> {
        let launcher = super::dev_launcher_dir();
        let source = super::dev_source()?;
        let candidates = [
            std::env::var_os("RESTREET_PYTHON").map(PathBuf::from),
            Some(launcher.join("resources/python/bin/python3")),
            Some(source.join(".venv/bin/python3")),
            Some(PathBuf::from("/opt/homebrew/bin/python3")),
            Some(PathBuf::from("/usr/local/bin/python3")),
            Some(PathBuf::from("/usr/bin/python3")),
        ];
        let python = candidates
            .into_iter()
            .flatten()
            .find(|p| p.is_file())
            .ok_or_else(|| "No Python 3 found (set RESTREET_PYTHON while developing).".to_string())?;
        Ok((source, python, launcher.join("resources/sdl2")))
    }

    /// CMake and the game find SDL2 here: the official SDL2.framework (fetch_sdl2.sh) or a plain lib/ + include/.
    fn sdl_env(sdl: &Path, env: &mut Vec<(String, String)>) {
        let framework = sdl.join("SDL2.framework");
        let s = |p: &Path| p.display().to_string();
        if framework.is_dir() {
            let config = [framework.join("Resources/CMake"), sdl.join("cmake")]
                .into_iter()
                .find(|d| d.join("SDL2Config.cmake").is_file() || d.join("sdl2-config.cmake").is_file());
            if let Some(config) = config {
                env.push(("SDL2_DIR".into(), s(&config)));
            }
            env.push(("CMAKE_FRAMEWORK_PATH".into(), s(sdl)));
            env.push(("CMAKE_PREFIX_PATH".into(), s(sdl)));
            env.push(("DYLD_FRAMEWORK_PATH".into(), s(sdl)));
        } else if sdl.join("lib/libSDL2.dylib").is_file() {
            env.push(("CMAKE_PREFIX_PATH".into(), s(sdl)));
            env.push(("DYLD_LIBRARY_PATH".into(), s(&sdl.join("lib"))));
        } else {
            return;
        }
        // A hint for the `restreet` command (doctor, build) that SDL2 comes with the app.
        env.push(("RESTREET_SDL2".into(), s(sdl)));
    }

    fn clang_paths(developer_dir: &Path) -> [PathBuf; 2] {
        [
            developer_dir.join("usr/bin/clang"),
            developer_dir.join("Toolchains/XcodeDefault.xctoolchain/usr/bin/clang"),
        ]
    }
}

impl Host for MacOs {
    fn data_dir(&self) -> PathBuf {
        if let Some(d) = std::env::var_os("RESTREET_DATA") {
            return PathBuf::from(d);
        }
        self.home.join("Library/Application Support/ReStreet")
    }

    fn restreet(&self) -> Result<Restreet, String> {
        let (source, python, sdl, bundled) = match self.bundled() {
            Some((s, p, sdl)) => (s, p, sdl, true),
            None => {
                let (s, p, sdl) = self.dev()?;
                (s, p, sdl, false)
            }
        };
        let python_bin = python.parent().map(Path::to_path_buf).unwrap_or_default();
        let inherited = std::env::var("PATH").unwrap_or_default();
        let path = if bundled {
            format!("{}:{SYSTEM_PATH}", python_bin.display())
        } else {
            format!("{}:{DEV_PATH}:{inherited}:{SYSTEM_PATH}", python_bin.display())
        };
        let mut env = vec![
            ("RESTREET_DATA".to_string(), self.data_dir().display().to_string()),
            ("PATH".to_string(), path),
            ("PYTHONUNBUFFERED".to_string(), "1".to_string()),
            // The bundle stays as signed: no .pyc written next to the bundled sources.
            ("PYTHONDONTWRITEBYTECODE".to_string(), "1".to_string()),
            ("PYTHONNOUSERSITE".to_string(), "1".to_string()),
            ("LC_ALL".to_string(), "en_US.UTF-8".to_string()),
            ("PYTHONIOENCODING".to_string(), "utf-8".to_string()),
        ];
        Self::sdl_env(&sdl, &mut env);
        Ok(Restreet { script: source.join("restreet"), source, python, bundled, env, env_remove: vec![] })
    }

    fn info(&self) -> HostInfo {
        let os_version = output("/usr/bin/sw_vers", &["-productVersion"]).unwrap_or_default();
        let chip = output("/usr/sbin/sysctl", &["-n", "machdep.cpu.brand_string"]).unwrap_or_default();
        let machine = output("/usr/bin/uname", &["-m"]).unwrap_or_default();
        // hw.optional.arm64 is 1 on Apple Silicon even when this process runs under Rosetta.
        let arm = output("/usr/sbin/sysctl", &["-n", "hw.optional.arm64"]).as_deref() == Some("1");
        HostInfo {
            os: "macOS".into(),
            os_version,
            chip,
            supported: arm && machine == "arm64",
            machine,
            device: "Mac".into(),
            requirement: "A Mac with Apple Silicon (M1 or newer)".into(),
            compiler_fix: Some(("Apple's Command Line Tools (the compiler)".into(), "xcode-select".into())),
            install_hint: None,
        }
    }

    fn compiler_ready(&self) -> bool {
        // Never run /usr/bin/clang itself: without the tools it opens the installer dialog.
        match output("/usr/bin/xcode-select", &["-p"]) {
            Some(dir) if !dir.is_empty() => Self::clang_paths(Path::new(&dir)).iter().any(|p| p.is_file()),
            _ => false,
        }
    }

    fn start_compiler_install(&self) -> Result<(), String> {
        // Opens Apple's "install the command line developer tools" dialog and returns; it exits non-zero
        // when they are installed already or the dialog is already open, which is fine here.
        Command::new("/usr/bin/xcode-select")
            .arg("--install")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|_| ())
            .map_err(|e| format!("Could not open the installer: {e}"))
    }

    fn reveal(&self, path: &Path) -> Result<(), String> {
        let p = path.display().to_string();
        if path.exists() {
            run_quiet("/usr/bin/open", &["-R", &p])
        } else if let Some(parent) = path.parent().filter(|d| d.exists()) {
            run_quiet("/usr/bin/open", &[&parent.display().to_string()])
        } else {
            Err(format!("{p} does not exist"))
        }
    }

    fn open_log_viewer(&self, path: &Path) -> Result<(), String> {
        run_quiet("/usr/bin/open", &["-a", "Console", &path.display().to_string()])
    }

    fn open_url(&self, url: &str) -> Result<(), String> {
        if !url.starts_with("https://") {
            return Err("only https:// addresses are opened".into());
        }
        run_quiet("/usr/bin/open", &[url])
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
