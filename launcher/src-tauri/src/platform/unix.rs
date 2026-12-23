//! What macOS and Linux share: process groups, and running small system programs quietly.

use std::process::{Command, Stdio};
use std::time::Duration;

/// Its own process group (id = its pid), so [`kill_tree`] also reaches cmake, ninja and the game.
pub fn prepare_child(cmd: &mut Command) {
    use std::os::unix::process::CommandExt;
    cmd.process_group(0);
}

/// SIGTERM to the whole group, SIGKILL three seconds later for what is still there.
pub fn kill_tree(pid: u32) {
    let group = format!("-{pid}");
    let _ = run_quiet("kill", &["-TERM", "--", &group]);
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(3));
        let _ = run_quiet("kill", &["-KILL", "--", &group]);
    });
}

/// The same without leaving a thread behind: back as soon as the group is gone, after some four seconds at most.
pub fn kill_tree_and_wait(pid: u32) {
    let group = format!("-{pid}");
    for (signal, checks) in [("-TERM", 60), ("-KILL", 20)] {
        let _ = run_quiet("kill", &[signal, "--", &group]);
        for _ in 0..checks {
            if run_quiet("kill", &["-0", "--", &group]).is_err() {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

/// A program's trimmed stdout when it succeeds.
pub fn output(program: &str, args: &[&str]) -> Option<String> {
    let out = Command::new(program).args(args).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).trim().to_string())
}

pub fn run_quiet(program: &str, args: &[&str]) -> Result<(), String> {
    let status = Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map_err(|e| format!("{program}: {e}"))?;
    if status.success() {
        Ok(())
    } else {
        Err(format!("{program} {} failed ({status})", args.join(" ")))
    }
}

/// Starts a program and does not wait for it (a file manager or browser keeps running).
#[cfg(target_os = "linux")]
pub fn spawn_detached(program: &str, args: &[&str]) -> Result<(), String> {
    Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map(|mut child| {
            std::thread::spawn(move || child.wait());
        })
        .map_err(|e| format!("{program}: {e}"))
}
