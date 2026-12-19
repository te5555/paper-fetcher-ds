"""Configuration management for paper-fetcher."""

import json
import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


def nju_home() -> Path:
    """Also find the NJU profile when the import CLI runs outside Codex."""
    return Path(os.environ.get("PAPER_FETCHER_HOME") or Path.home() / ".hku-paper-codex" / "nju").expanduser()


DEFAULT_BASE_DIR = (
    nju_home() if os.environ.get("PAPER_FETCHER_INSTITUTION") == "nju"
    else Path(os.environ.get("PAPER_FETCHER_HOME") or Path.home() / ".paper-fetcher").expanduser()
)


@dataclass
class Config:
    """Paper fetcher configuration."""

    proxy_base: str = "https://eproxy.lib.hku.hk/login?url="
    email: str = ""  # Set via 'paper-fetcher config-cmd --email your@email.com'
    output_dir: str = ""
    cache_dir: str = ""
    cookie_path: str = ""
    chrome_profile_dir: str = ""
    request_delay_min: float = 2.0
    request_delay_max: float = 5.0
    open_access_only: bool = False
    institution: str = ""

    def __post_init__(self):
        # A host may limit a saved profile to public sources for this process.
        mode = os.environ.get("PAPER_FETCHER_OPEN_ACCESS_ONLY")
        if mode is not None:
            self.open_access_only = mode.strip().lower() not in ("0", "false", "no")
        self.institution = os.environ.get("PAPER_FETCHER_INSTITUTION", self.institution)
        if self.institution not in ("", "nju", "hku", "public"):
            raise ValueError("Unknown PAPER_FETCHER_INSTITUTION. Use nju, hku or public.")
        if self.institution in ("nju", "public"):
            self.open_access_only = True
        base = DEFAULT_BASE_DIR
        if not self.output_dir:
            self.output_dir = str(base / "papers")
        if not self.cache_dir:
            self.cache_dir = str(base / "cache")
        if not self.cookie_path:
            self.cookie_path = str(base / "cookies.json")
        if not self.chrome_profile_dir:
            self.chrome_profile_dir = str(base / "chrome-profile")

    @property
    def try_public_article(self) -> bool:
        """Keep anonymous DOI and publisher access when Codex enables HKU."""
        return self.institution != "nju" and (
            self.open_access_only or os.environ.get("PAPER_FETCHER_CODEX") == "1"
        )

    def ensure_dirs(self):
        """Create all necessary directories."""
        for d in [self.output_dir, self.cache_dir]:
            Path(d).mkdir(parents=True, exist_ok=True)
        if self.institution != "nju":
            Path(self.chrome_profile_dir).mkdir(parents=True, exist_ok=True)
            Path(self.cookie_path).parent.mkdir(parents=True, exist_ok=True)

    def save(self, path: Path | None = None):
        """Save config to JSON file."""
        path = path or (DEFAULT_BASE_DIR / "config.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        """Load config from JSON file, falling back to defaults."""
        path = path or (DEFAULT_BASE_DIR / "config.json")
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
            except (json.JSONDecodeError, TypeError) as e:
                logger.warning("Failed to load config from %s: %s. Using defaults.", path, e)
        return cls()
