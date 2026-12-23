//! Runs the `restreet` command and turns its output into events for the screens.
//!
//! Contract: `<python> <restreet> <cmd> ... --json` prints one JSON object per line on stdout:
//!   {"event": "stage", "name": "translate", "index": 2, "count": 5}
//!   {"event": "progress", "done": 120, "total": 400}
//!   {"event": "log", "level": "info", "text": "..."}
//!   {"event": "error", "code": "wrong_disc", "text": "..."}
//!   {"event": "result", ...command-specific fields...}
//!   {"event": "done", "ok": true}
//! Parsing is defensive: unknown events and fields are ignored, lines that are not JSON objects become log
//! lines, and stderr is read too. Every raw line goes to a log file in `<data>/logs/` and to a ring buffer
//! (the last lines, for Copy diagnostics).

use crate::platform::{Host, Restreet};
use serde::Serialize;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, VecDeque};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tokio::io::{AsyncBufReadExt, AsyncRead, BufReader};
use tokio::sync::mpsc;

/// One event from the `restreet` command, in the same shape it is sent to the page (`{"event": ...}`).
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum Event {
    Stage {
        name: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        index: Option<u64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        count: Option<u64>,
        /// A human label, if the command sends one (`label` or `text`).
        #[serde(skip_serializing_if = "Option::is_none")]
        label: Option<String>,
        /// Done by an earlier run (setup resumes).
        #[serde(skip_serializing_if = "std::ops::Not::not")]
        skipped: bool,
    },
    Progress {
        done: u64,
        #[serde(skip_serializing_if = "Option::is_none")]
        total: Option<u64>,
    },
    Log { level: String, text: String },
    Error { code: String, text: String },
    /// Command-specific data: the object without its `event` key.
    Result { data: Value },
    Done { ok: bool },
}

fn log(level: &str, text: &str) -> Event {
    Event::Log { level: level.to_string(), text: text.to_string() }
}

fn number(v: Option<&Value>) -> Option<u64> {
    let v = v?;
    v.as_u64().or_else(|| v.as_f64().filter(|f| f.is_finite() && *f >= 0.0).map(|f| f as u64))
}

fn string(map: &Map<String, Value>, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|k| map.get(*k).and_then(Value::as_str)).map(str::to_string)
}

/// Turns one line of output into an event. `None` for blank lines and for events this launcher does not know.
pub fn parse_line(raw: &str) -> Option<Event> {
    let line = raw.trim_end_matches(['\r', '\n']);
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    if trimmed.starts_with('{') {
        if let Ok(Value::Object(map)) = serde_json::from_str::<Value>(trimmed) {
            let kind = map.get("event").and_then(Value::as_str).map(str::to_string);
            return match kind {
                Some(kind) => from_object(&kind, map),
                None => Some(log("info", line)),
            };
        }
    }
    Some(log("info", line))
}

fn from_object(kind: &str, mut map: Map<String, Value>) -> Option<Event> {
    match kind {
        "stage" => Some(Event::Stage {
            name: string(&map, &["name"]).unwrap_or_else(|| "working".into()),
            index: number(map.get("index")),
            count: number(map.get("count")),
            label: string(&map, &["label", "text"]),
            skipped: map.get("skipped").and_then(Value::as_bool).unwrap_or(false),
        }),
        "progress" => Some(Event::Progress { done: number(map.get("done"))?, total: number(map.get("total")) }),
        "log" => {
            let level = string(&map, &["level"]).unwrap_or_else(|| "info".into());
            Some(Event::Log { level, text: string(&map, &["text", "message"]).unwrap_or_default() })
        }
        "error" => {
            let code = string(&map, &["code"]).unwrap_or_else(|| "error".into());
            let text = string(&map, &["text", "message"]).unwrap_or_else(|| code.clone());
            Some(Event::Error { code, text })
        }
        "result" => {
            map.remove("event");
            // Accept both {"event":"result","items":[...]} and {"event":"result","data":{"items":[...]}}.
            let data = match map.get("data") {
                Some(Value::Object(inner)) if map.len() == 1 => Value::Object(inner.clone()),
                _ => Value::Object(map),
            };
            Some(Event::Result { data })
        }
        "done" => Some(Event::Done { ok: map.get("ok").and_then(Value::as_bool).unwrap_or(false) }),
        _ => None,
    }
}

const LOG_PATH_MAX: usize = 4096;

/// Paths to a `.log` file mentioned in a line (`play` prints where the crash log is), longest first.
/// Paths may hold spaces ("Application Support"), so every `/` or `~/` that starts a word is a candidate
/// start; the caller keeps the first that exists.
pub fn log_path_candidates(text: &str) -> Vec<String> {
    let Some(end) = text.rfind(".log").map(|i| i + 4) else { return Vec::new() };
    if text[end..].chars().next().is_some_and(|c| c.is_alphanumeric() || c == '_') {
        return Vec::new();
    }
    // The end is enough: a failed link is one line with thousands of paths, and every one of them would be a candidate.
    let mut from = end.saturating_sub(LOG_PATH_MAX);
    while !text.is_char_boundary(from) {
        from += 1;
    }
    let head = &text[from..end];
    let mut out = Vec::new();
    let mut prev = text[..from].chars().next_back();
    for (i, c) in head.char_indices() {
        let starts_word = prev.map_or(true, |p| p.is_whitespace() || "\"'(=:".contains(p));
        if starts_word && (c == '/' || head[i..].starts_with("~/")) {
            out.push(head[i..].to_string());
        }
        prev = Some(c);
    }
    out
}

/// The mentioned log that exists (with `~` expanded), else the shortest candidate.
pub fn find_log_path(text: &str) -> Option<String> {
    let candidates = log_path_candidates(text);
    let expand = |p: &str| match (p.strip_prefix("~/"), std::env::var_os("HOME")) {
        (Some(rest), Some(home)) => Path::new(&home).join(rest).display().to_string(),
        _ => p.to_string(),
    };
    candidates.iter().map(|p| expand(p)).find(|p| Path::new(p).is_file()).or_else(|| candidates.last().map(|p| expand(p)))
}

/// The last lines of output across runs (Copy diagnostics shows the last 200).
pub struct LogRing {
    lines: VecDeque<String>,
    cap: usize,
}

impl LogRing {
    pub fn new(cap: usize) -> Self {
        LogRing { lines: VecDeque::with_capacity(cap.min(4096)), cap: cap.max(1) }
    }
    pub fn push(&mut self, line: String) {
        if self.lines.len() == self.cap {
            self.lines.pop_front();
        }
        self.lines.push_back(line);
    }
    pub fn tail(&self, n: usize) -> Vec<String> {
        self.lines.iter().skip(self.lines.len().saturating_sub(n)).cloned().collect()
    }
}

/// The child that is running now, so `cancel` can stop it.
pub struct Current {
    pub pid: u32,
    /// The `restreet` subcommand (`setup`, `play`, ...).
    pub cmd: String,
    pub cancelled: Arc<AtomicBool>,
    /// For `play`: the game window is open (stage `game`). Before that (save card, warm-up) nothing is on screen.
    pub game_open: Arc<AtomicBool>,
}

/// The run that is going on and those that wait for their turn. One lock for both, held while a child starts, so a cancel
/// finds either the child or a run that has not started and now never will.
#[derive(Default)]
pub struct Jobs {
    pub current: Option<Current>,
    /// How many [`Ticket`]s are out.
    tickets: usize,
    /// How many times the player cancelled: a ticket from before the last one is void.
    cancels: u64,
    /// The launcher is quitting: nothing starts any more.
    closing: bool,
}

/// Held by a run the player asked for, from the request to its end: cancelling stops it even while it waits for another run.
/// The launcher's own questions (`version`, `mods`) have none and are asked anyway.
pub struct Ticket<'a> {
    jobs: &'a Mutex<Jobs>,
    cancels: u64,
}

impl<'a> Ticket<'a> {
    pub fn new(jobs: &'a Mutex<Jobs>) -> Self {
        let mut j = jobs.lock().unwrap();
        j.tickets += 1;
        Ticket { jobs, cancels: j.cancels }
    }
}

impl Drop for Ticket<'_> {
    fn drop(&mut self) {
        self.jobs.lock().unwrap().tickets -= 1;
    }
}

/// The versions `version --json` reports (protocol 1, docs/json-protocol.md). Each is optional: an older `restreet` has
/// none of `components`, `formats` and `protocol`, and a value of another type counts as missing.
#[derive(Debug, Clone, Serialize, Default, PartialEq)]
pub struct VersionInfo {
    pub version: Option<String>,
    pub commit: Option<String>,
    pub components: Option<BTreeMap<String, String>>,
    pub formats: Option<BTreeMap<String, u64>>,
    pub protocol: Option<u64>,
}

impl VersionInfo {
    pub fn from_result(v: &Value) -> Self {
        let text = |k: &str| v.get(k).and_then(Value::as_str).map(str::to_string);
        let map = |k: &str| v.get(k).and_then(Value::as_object);
        VersionInfo {
            version: text("version"),
            commit: text("commit"),
            components: map("components")
                .map(|m| m.iter().filter_map(|(k, x)| Some((k.clone(), x.as_str()?.to_string()))).collect()),
            formats: map("formats").map(|m| m.iter().filter_map(|(k, x)| Some((k.clone(), x.as_u64()?))).collect()),
            protocol: v.get("protocol").and_then(Value::as_u64),
        }
    }

    /// One line for diagnostics: "runtime 0.1.0, launcher 0.1.0, ...; formats mod 2, ...; protocol 1".
    pub fn summary(&self) -> String {
        let Some(c) = &self.components else { return "not reported (an older restreet)".into() };
        let mut t = c.iter().map(|(k, v)| format!("{k} {v}")).collect::<Vec<_>>().join(", ");
        if let Some(f) = &self.formats {
            t += &format!("; formats {}", f.iter().map(|(k, v)| format!("{k} {v}")).collect::<Vec<_>>().join(", "));
        }
        if let Some(p) = self.protocol {
            t += &format!("; protocol {p}");
        }
        t
    }
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct ErrorInfo {
    pub code: String,
    pub text: String,
}

/// What a run of the `restreet` command came to.
#[derive(Debug, Clone, Serialize, Default)]
pub struct Outcome {
    pub ok: bool,
    pub exit_code: Option<i32>,
    pub cancelled: bool,
    /// The data of the last `result` event.
    pub result: Option<Value>,
    /// The last `error` event.
    pub error: Option<ErrorInfo>,
    /// The full output of this run, written by the launcher.
    pub log_path: Option<String>,
    /// A `.log` path the command itself printed (the game's crash log for `play`).
    pub mentioned_log: Option<String>,
    /// The last lines of this run, for messages.
    pub tail: Vec<String>,
}

const TAIL: usize = 40;
const KEEP_LOGS: usize = 40;
/// How long the output may go on after the command itself ended (what was still in the pipes).
const DRAIN: Duration = Duration::from_secs(2);

/// Milliseconds: two runs of one command in the same second are two logs. (Older logs, named by the second, sort first.)
fn stamp() -> u128 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

fn open_log(dir: &Path, cmd: &str) -> Option<(PathBuf, std::fs::File)> {
    std::fs::create_dir_all(dir).ok()?;
    prune_logs(dir);
    let safe: String = cmd.chars().map(|c| if c.is_ascii_alphanumeric() || c == '-' { c } else { '_' }).collect();
    // a run that starts in the same millisecond as the one before takes the next free name, never the other's log
    let first = stamp();
    for at in first..first + 1000 {
        let path = dir.join(format!("launcher-{at}-{safe}.log"));
        match std::fs::File::create_new(&path) {
            Ok(file) => return Some((path, file)),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(_) => return None,
        }
    }
    None
}

fn prune_logs(dir: &Path) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    let mut logs: Vec<PathBuf> = entries
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.starts_with("launcher-") && n.ends_with(".log")))
        .collect();
    if logs.len() < KEEP_LOGS {
        return;
    }
    logs.sort();
    for old in &logs[..logs.len() + 1 - KEEP_LOGS] {
        let _ = std::fs::remove_file(old);
    }
}

async fn pump<R: AsyncRead + Unpin>(reader: R, is_err: bool, tx: mpsc::Sender<(bool, String)>) {
    let mut reader = BufReader::new(reader);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf).await {
            Ok(0) | Err(_) => break,
            Ok(_) => {
                let line = String::from_utf8_lossy(&buf).trim_end_matches(['\r', '\n']).to_string();
                if tx.send((is_err, line)).await.is_err() {
                    break;
                }
            }
        }
    }
}

/// Shared pieces a run needs from the app state.
pub struct Runner<'a> {
    pub host: &'a Arc<dyn Host>,
    pub ring: &'a Mutex<LogRing>,
    pub jobs: &'a Mutex<Jobs>,
    pub last_log: &'a Mutex<Option<PathBuf>>,
}

impl Runner<'_> {
    /// Runs `restreet <args>` to the end, sending each event to `sink`. Only one run at a time is expected
    /// (the caller holds the job lock); `cancel` kills it, or keeps it from starting when it has a `ticket`.
    pub async fn run(
        &self,
        restreet: &Restreet,
        args: &[String],
        ticket: Option<&Ticket<'_>>,
        sink: &(dyn Fn(Event) + Send + Sync),
    ) -> Result<Outcome, String> {
        let data = self.host.data_dir();
        std::fs::create_dir_all(&data).map_err(|e| format!("Cannot create {}: {e}", data.display()))?;
        let cmd_name = args.first().cloned().unwrap_or_default();
        let log = open_log(&data.join("logs"), &cmd_name);
        let (log_path, mut log_file) = match log {
            Some((p, f)) => (Some(p), Some(std::io::BufWriter::new(f))),
            None => (None, None),
        };
        if let Some(f) = log_file.as_mut() {
            let _ = writeln!(f, "$ {} {} {}", restreet.python.display(), restreet.script.display(), args.join(" "));
        }
        *self.last_log.lock().unwrap() = log_path.clone();

        let mut std_cmd = std::process::Command::new(&restreet.python);
        std_cmd
            .arg(&restreet.script)
            .args(args)
            .current_dir(&data)
            .env_remove("PYTHONHOME")
            .env_remove("PYTHONPATH");
        for name in &restreet.env_remove {
            std_cmd.env_remove(name);
        }
        std_cmd
            .envs(restreet.env.iter().map(|(k, v)| (k.as_str(), v.as_str())))
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped());
        self.host.prepare_child(&mut std_cmd);
        let mut cmd = tokio::process::Command::from(std_cmd);
        cmd.kill_on_drop(true);
        let mut outcome = Outcome { log_path: log_path.as_ref().map(|p| p.display().to_string()), ..Default::default() };
        let cancelled = Arc::new(AtomicBool::new(false));
        let game_open = Arc::new(AtomicBool::new(false));
        let (mut child, pid) = {
            let mut jobs = self.jobs.lock().unwrap();
            if jobs.closing || ticket.is_some_and(|t| t.cancels != jobs.cancels) {
                if let Some(f) = log_file.as_mut() {
                    let _ = writeln!(f, "[cancelled before it started]");
                }
                outcome.cancelled = true;
                return Ok(outcome);
            }
            let child = cmd.spawn().map_err(|e| format!("Could not start ReStreet ({}): {e}", restreet.python.display()))?;
            let pid = child.id();
            jobs.current = pid.map(|pid| Current { pid, cmd: cmd_name.clone(), cancelled: cancelled.clone(), game_open: game_open.clone() });
            (child, pid)
        };

        // bounded: a child that writes faster than its lines are handled waits, instead of filling the memory
        let (tx, mut rx) = mpsc::channel(256);
        if let Some(out) = child.stdout.take() {
            tokio::spawn(pump(out, false, tx.clone()));
        }
        if let Some(err) = child.stderr.take() {
            tokio::spawn(pump(err, true, tx.clone()));
        }
        drop(tx);

        let mut done: Option<bool> = None;
        let mut tail: VecDeque<String> = VecDeque::with_capacity(TAIL);
        let mut ended = None;
        let mut leftover = false;
        let mut deadline = tokio::time::Instant::now();
        loop {
            // The output normally ends with the command. When the command dies alone (killed, out of memory), what it started
            // may live on and hold the pipes: waiting for that would block every later run. A game on screen is waited for.
            let game_on = cmd_name == "play" && game_open.load(Ordering::SeqCst);
            let (is_err, line) = tokio::select! {
                biased; // the end first: a leftover that never stops writing must not hide it
                status = child.wait(), if ended.is_none() => {
                    ended = Some(status);
                    deadline = tokio::time::Instant::now() + DRAIN;
                    continue;
                }
                _ = tokio::time::sleep_until(deadline), if ended.is_some() && !game_on && !leftover => {
                    leftover = true;
                    rx.close(); // what was read until now still comes out, then None
                    continue;
                }
                line = rx.recv() => match line {
                    Some(line) => line,
                    None => break,
                },
            };
            if let Some(f) = log_file.as_mut() {
                let _ = writeln!(f, "{}{line}", if is_err { "! " } else { "" });
                let _ = f.flush(); // readable while the command runs (Show log), and kept if the launcher dies
            }
            self.ring.lock().unwrap().push(line.clone());
            let Some(mut event) = parse_line(&line) else { continue };
            if matches!(&event, Event::Stage { name, .. } if name == "game") {
                game_open.store(true, Ordering::SeqCst);
            }
            if is_err {
                if let Event::Log { level, .. } = &mut event {
                    if level.as_str() == "info" {
                        *level = "warn".into();
                    }
                }
            }
            match &event {
                Event::Log { text, .. } => {
                    if tail.len() == TAIL {
                        tail.pop_front();
                    }
                    tail.push_back(text.clone());
                    if let Some(p) = find_log_path(text) {
                        outcome.mentioned_log = Some(p);
                    }
                }
                Event::Error { code, text } => {
                    if let Some(p) = find_log_path(text) {
                        outcome.mentioned_log = Some(p);
                    }
                    outcome.error = Some(ErrorInfo { code: code.clone(), text: text.clone() })
                }
                Event::Result { data } => {
                    // `play`: the game's own log of this run, else the whole output's log.
                    if let Some(p) = ["game_log", "log"].iter().find_map(|k| data.get(*k).and_then(Value::as_str)) {
                        outcome.mentioned_log = Some(p.to_string());
                    }
                    outcome.result = Some(data.clone())
                }
                Event::Done { ok } => done = Some(*ok),
                _ => {}
            }
            sink(event);
        }

        let status = match ended {
            Some(status) => status,
            None => child.wait().await,
        };
        // What a command that was stopped or died leaves behind would write the same files as the next run, which starts when this
        // returns: wait until it is gone. (Not on Windows: without its parent taskkill cannot find it, and the id may be reused.)
        let died = !status.as_ref().is_ok_and(|s| s.success());
        let game_on = cmd_name == "play" && game_open.load(Ordering::SeqCst);
        if let Some(pid) = pid.filter(|_| cfg!(unix) && (leftover || cancelled.load(Ordering::SeqCst) || (died && !game_on))) {
            let host = self.host.clone();
            let _ = tokio::task::spawn_blocking(move || host.kill_tree_and_wait(pid)).await;
        }
        self.jobs.lock().unwrap().current = None;
        let status = status.map_err(|e| e.to_string())?;
        if let Some(f) = log_file.as_mut() {
            let _ = writeln!(f, "[exit: {status}]");
            let _ = f.flush();
        }
        outcome.exit_code = status.code();
        outcome.cancelled = cancelled.load(Ordering::SeqCst);
        // `done` decides when the command sends it; a non-zero exit always means failure.
        outcome.ok = !outcome.cancelled && status.success() && done.unwrap_or(true);
        outcome.tail = tail.into_iter().collect();
        Ok(outcome)
    }
}

/// Stops the running child, if any, and the runs with a ticket that wait for it. Returns whether there was one.
pub fn cancel(host: &dyn Host, jobs: &Mutex<Jobs>) -> bool {
    let mut jobs = jobs.lock().unwrap();
    jobs.cancels += 1;
    if let Some(c) = &jobs.current {
        c.cancelled.store(true, Ordering::SeqCst);
        host.kill_tree(c.pid);
    }
    jobs.current.is_some() || jobs.tickets > 0
}

/// The launcher quits: nothing starts any more, and what runs is gone when this returns (a thread that waits to force it would
/// end with the launcher). A game in its window is left to the player; the save card and warm-up before it are not.
pub fn close(host: &dyn Host, jobs: &Mutex<Jobs>) {
    let pid = {
        let mut jobs = jobs.lock().unwrap();
        jobs.closing = true;
        match &jobs.current {
            Some(c) if !(c.cmd == "play" && c.game_open.load(Ordering::SeqCst)) => {
                c.cancelled.store(true, Ordering::SeqCst);
                c.pid
            }
            _ => return,
        }
    };
    host.kill_tree_and_wait(pid);
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn version_fields() {
        let old = json!({"version": "v0.1.0", "commit": null, "python": "3.12.8", "platform": "linux", "machine": "x86_64"});
        let v = VersionInfo::from_result(&old);
        assert_eq!((v.version.as_deref(), v.commit.clone(), v.components.is_none(), v.formats.clone(), v.protocol), (Some("v0.1.0"), None, true, None, None));
        assert_eq!(v.summary(), "not reported (an older restreet)");
        let new = json!({"version": "v0.2.0", "commit": "abc", "protocol": 1,
            "components": {"runtime": "0.2.0", "engine": "0.2.0", "odd": 3}, "formats": {"mod": 2, "save_state": 11, "odd": "x"}});
        let v = VersionInfo::from_result(&new);
        assert_eq!(v.protocol, Some(1));
        assert_eq!(v.components.as_ref().unwrap().get("runtime").map(String::as_str), Some("0.2.0"));
        assert_eq!(v.formats.as_ref().unwrap().len(), 2);
        assert_eq!(v.summary(), "engine 0.2.0, runtime 0.2.0; formats mod 2, save_state 11; protocol 1");
        assert_eq!(VersionInfo::from_result(&json!({"protocol": "1", "components": []})), VersionInfo::default());
    }

    #[test]
    fn stage() {
        assert_eq!(
            parse_line(r#"{"event": "stage", "name": "translate", "index": 2, "count": 5}"#),
            Some(Event::Stage { name: "translate".into(), index: Some(2), count: Some(5), label: None, skipped: false })
        );
    }

    #[test]
    fn skipped_stage() {
        assert_eq!(
            parse_line(r#"{"event":"stage","name":"extract","index":2,"count":5,"skipped":true}"#),
            Some(Event::Stage { name: "extract".into(), index: Some(2), count: Some(5), label: None, skipped: true })
        );
    }

    #[test]
    fn stage_with_missing_fields_and_label() {
        assert_eq!(
            parse_line(r#"{"event":"stage","label":"Compiling"}"#),
            Some(Event::Stage { name: "working".into(), index: None, count: None, label: Some("Compiling".into()), skipped: false })
        );
    }

    #[test]
    fn progress() {
        assert_eq!(parse_line(r#"{"event":"progress","done":120,"total":400}"#), Some(Event::Progress { done: 120, total: Some(400) }));
        assert_eq!(parse_line(r#"{"event":"progress","done":3.0}"#), Some(Event::Progress { done: 3, total: None }));
        // No `done`: not a usable progress event.
        assert_eq!(parse_line(r#"{"event":"progress","total":4}"#), None);
        assert_eq!(parse_line(r#"{"event":"progress","done":-1}"#), None);
    }

    #[test]
    fn log_and_error() {
        assert_eq!(parse_line(r#"{"event":"log","level":"warn","text":"hot"}"#), Some(log("warn", "hot")));
        assert_eq!(parse_line(r#"{"event":"log","text":"x"}"#), Some(log("info", "x")));
        assert_eq!(
            parse_line(r#"{"event":"error","code":"wrong_disc","text":"This is not SLES-53797"}"#),
            Some(Event::Error { code: "wrong_disc".into(), text: "This is not SLES-53797".into() })
        );
        assert_eq!(parse_line(r#"{"event":"error"}"#), Some(Event::Error { code: "error".into(), text: "error".into() }));
    }

    #[test]
    fn done() {
        assert_eq!(parse_line(r#"{"event":"done","ok":true}"#), Some(Event::Done { ok: true }));
        assert_eq!(parse_line(r#"{"event":"done","ok":false}"#), Some(Event::Done { ok: false }));
        assert_eq!(parse_line(r#"{"event":"done"}"#), Some(Event::Done { ok: false }));
    }

    #[test]
    fn result_keeps_fields_without_event() {
        let line = r#"{"event":"result","items":[{"id":"clang","ok":false,"label":"Compiler","fix":"xcode-select"}]}"#;
        let Some(Event::Result { data }) = parse_line(line) else { panic!("not a result") };
        assert_eq!(data, json!({"items":[{"id":"clang","ok":false,"label":"Compiler","fix":"xcode-select"}]}));
        let Some(Event::Result { data }) = parse_line(r#"{"event":"result","data":{"tag":"v1.0.0"}}"#) else { panic!() };
        assert_eq!(data, json!({"tag":"v1.0.0"}));
    }

    #[test]
    fn unknown_events_and_fields_are_ignored() {
        assert_eq!(parse_line(r#"{"event":"telemetry","x":1}"#), None);
        assert_eq!(parse_line(r#"{"event":"done","ok":true,"extra":[1,2]}"#), Some(Event::Done { ok: true }));
    }

    #[test]
    fn non_json_becomes_log() {
        assert_eq!(parse_line("+ cmake --build build"), Some(log("info", "+ cmake --build build")));
        assert_eq!(parse_line("{not json"), Some(log("info", "{not json")));
        assert_eq!(parse_line("[1,2]"), Some(log("info", "[1,2]")));
        assert_eq!(parse_line(r#"{"no_event":1}"#), Some(log("info", r#"{"no_event":1}"#)));
        assert_eq!(parse_line("   "), None);
        assert_eq!(parse_line("line\r\n"), Some(log("info", "line")));
    }

    #[test]
    fn event_serializes_like_the_command() {
        let v = serde_json::to_value(Event::Stage { name: "disc".into(), index: Some(1), count: Some(5), label: None, skipped: false }).unwrap();
        assert_eq!(v, json!({"event":"stage","name":"disc","index":1,"count":5}));
        let v = serde_json::to_value(Event::Stage { name: "extract".into(), index: None, count: None, label: None, skipped: true }).unwrap();
        assert_eq!(v, json!({"event":"stage","name":"extract","skipped":true}));
        let v = serde_json::to_value(Event::Done { ok: true }).unwrap();
        assert_eq!(v, json!({"event":"done","ok":true}));
    }

    #[test]
    fn logs_of_the_same_millisecond_are_apart() {
        let dir = std::env::temp_dir().join(format!("restreet-log-names-{}", std::process::id()));
        let paths: std::collections::HashSet<_> = (0..KEEP_LOGS - 1).map(|_| open_log(&dir, "mod-switch").unwrap().0).collect();
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(paths.len(), KEEP_LOGS - 1);
    }

    #[test]
    fn log_path_in_text() {
        let text = "The game stopped (code 139). Log: /Users/a/Library/Application Support/ReStreet/logs/x.log";
        assert_eq!(
            log_path_candidates(text),
            vec!["/Users/a/Library/Application Support/ReStreet/logs/x.log".to_string()]
        );
        assert_eq!(log_path_candidates("crash log: /tmp/restreet/crash-1.log."), vec!["/tmp/restreet/crash-1.log"]);
        assert_eq!(log_path_candidates("see ~/logs/a.log, then retry"), vec!["~/logs/a.log"]);
        assert_eq!(log_path_candidates("a /b c /d/x.log"), vec!["/b c /d/x.log", "/d/x.log"]);
        assert!(log_path_candidates("nothing here").is_empty());
        assert!(log_path_candidates("/a/b.logger").is_empty());
        // None of these exist: the shortest is kept.
        assert_eq!(find_log_path("x /no such/dir /nope/y.log").as_deref(), Some("/nope/y.log"));
    }

    #[test]
    fn log_path_in_a_huge_line() {
        // a failed link prints one command with thousands of paths
        let line = format!("{}see /tmp/a b/x.log", "/w/obj.o ".repeat(3_000));
        let started = std::time::Instant::now();
        let found = log_path_candidates(&line);
        assert!(started.elapsed().as_secs() < 1 && found.iter().map(String::len).sum::<usize>() < 1_000_000);
        assert_eq!(found.last().map(String::as_str), Some("/tmp/a b/x.log"));
    }

    #[test]
    fn ring_keeps_the_last_lines() {
        let mut r = LogRing::new(3);
        for i in 0..5 {
            r.push(i.to_string());
        }
        assert_eq!(r.tail(10), vec!["2", "3", "4"]);
        assert_eq!(r.tail(2), vec!["3", "4"]);
    }
}
