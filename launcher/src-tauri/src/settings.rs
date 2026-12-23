//! What the launcher remembers between starts: `<data>/launcher.json`. Nothing about the game itself.

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct Settings {
    /// The disc image chosen last (setup resumes with it).
    pub disc: Option<String>,
    /// `setup` finished once.
    pub setup_done: bool,
    /// The `restreet` release tag the game was last built with; a different bundled tag means `build` again.
    pub restreet_tag: Option<String>,
    /// A launcher release the player chose not to be told about again.
    pub skipped_update: Option<String>,
    pub controller_source: crate::controller::Source,
}

pub fn file(data: &Path) -> PathBuf {
    data.join("launcher.json")
}

impl Settings {
    /// A value this launcher cannot read (another launcher version's, or edited by hand) counts as missing; the others are kept,
    /// so it does not send the player through setup again.
    pub fn load(data: &Path) -> Settings {
        let text = std::fs::read_to_string(file(data)).unwrap_or_default();
        let Ok(Value::Object(mut all)) = serde_json::from_str(&text) else { return Settings::default() };
        all.retain(|k, v| serde_json::from_value::<Settings>(json!({ k.as_str(): v.clone() })).is_ok());
        serde_json::from_value(Value::Object(all)).unwrap_or_default()
    }

    pub fn save(&self, data: &Path) -> Result<(), String> {
        std::fs::create_dir_all(data).map_err(|e| e.to_string())?;
        let tmp = data.join("launcher.json.new");
        let text = serde_json::to_string_pretty(self).map_err(|e| e.to_string())?;
        std::fs::write(&tmp, text).map_err(|e| e.to_string())?;
        std::fs::rename(&tmp, file(data)).map_err(|e| e.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_or_missing_fields_load() {
        let s: Settings = serde_json::from_str(r#"{"disc":"/a.iso","future":1}"#).unwrap();
        assert_eq!(s.disc.as_deref(), Some("/a.iso"));
        assert!(!s.setup_done);
        assert_eq!(s.controller_source, crate::controller::Source::Auto);
        let s: Settings = serde_json::from_str(r#"{"setup_done":true,"controller_source":"steam"}"#).unwrap();
        assert_eq!(s.controller_source, crate::controller::Source::Steam);
        assert!(s.setup_done);
    }

    #[test]
    fn one_bad_value_does_not_lose_the_rest() {
        let data = std::env::temp_dir().join(format!("restreet settings é {}", std::process::id()));
        std::fs::create_dir_all(&data).unwrap();
        let text = r#"{"disc":"/a b/é.iso","setup_done":true,"restreet_tag":7,"skipped_update":null,"controller_source":{"new":1}}"#;
        std::fs::write(file(&data), text).unwrap();
        let s = Settings::load(&data);
        assert_eq!((s.disc.as_deref(), s.setup_done, s.restreet_tag.as_deref()), (Some("/a b/é.iso"), true, None));
        assert_eq!(s.controller_source, crate::controller::Source::Auto);
        s.save(&data).unwrap();
        assert_eq!(Settings::load(&data).disc, s.disc);
        for broken in ["", "{\"disc\":", "[1]", "null"] {
            std::fs::write(file(&data), broken).unwrap();
            assert!(!Settings::load(&data).setup_done);
        }
        std::fs::remove_dir_all(data).unwrap();
    }
}
