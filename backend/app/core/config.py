"""Application settings, read from environment variables or the backend/.env file."""

from functools import cached_property
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The backend/ folder (this file is backend/app/core/config.py).
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # Environment variables override values in .env; unknown keys in .env are ignored.
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_name: str = "ProfPilot AI API"

    # Comma-separated list of browser origins allowed to call the API (CORS).
    cors_origins: str = "http://localhost:3000"

    # --- Supabase -----------------------------------------------------------
    # Both values are public (the browser has them too). The API calls Supabase
    # with the professor's own access token, so Row Level Security applies to
    # everything it reads or writes. No secret or service_role key is used.
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    # Rows asked for per request when a read pages through a large result. Must not exceed the project's
    # PostgREST max_rows (Supabase's default, and supabase/config.toml, is 1000): a smaller page only
    # means more requests, a larger one would silently cut results short.
    supabase_page_size: int = Field(default=1000, ge=1)

    # --- OpenAI -------------------------------------------------------------
    # Server-only. SecretStr keeps the key out of logs, reprs and error messages.
    openai_api_key: SecretStr | None = None
    # The models, in one place. Each can be overridden with an environment
    # variable of the same name, e.g. REASONING_MODEL=...
    reasoning_model: str = "gpt-6.1-sol"
    # A much cheaper model for routine work that writes no exam content: reading and summarizing
    # uploads, reading pictures, the setup and builder chats, and previous-exam style.
    light_model: str = "gpt-6-luna"
    realtime_model: str = "gpt-realtime-2.1"
    embedding_model: str = "text-embedding-3-small"
    # Must match the vector(1536) column in the document_chunks table.
    embedding_dimensions: int = 1536
    realtime_voice: str = "marin"
    realtime_transcription_model: str = "gpt-live-transcribe"
    # How long a browser's voice credential stays valid before a call must start
    # (the call itself may last longer). OpenAI accepts 10–7200 seconds.
    realtime_client_secret_seconds: int = 120
    openai_timeout_seconds: float = 600.0
    openai_max_retries: int = 2

    ppt_text_model: str = "gpt-6.3-astra"
    ppt_operation_models: dict[str, str] = Field(default_factory=dict)
    ppt_vision_model: str = ""
    ppt_image_model: str = "gpt-image-2.6-sunburst"
    ppt_enable_image_generation: bool = True
    ppt_enable_online_image_search: bool = False
    ppt_max_slides: int = Field(default=100, ge=1, le=100)
    ppt_batch_size: int = Field(default=5, ge=1, le=10)
    ppt_workers: int = Field(default=3, ge=1, le=12)
    ppt_queue_size: int = Field(default=50, ge=1)
    ppt_max_qa_iterations: int = Field(default=1, ge=0, le=2)
    ppt_renderer_path: str = ""
    ppt_soffice: str = ""
    ppt_font_dir: str = ""  # extra .ttf fonts for measuring slide text; system font folders are searched too
    ppt_pricing_json: str = (
        '{"gpt-6.3-astra":{"input":8,"cache_write":10,"cached_input":0.4,"output":40},'
        '"gpt-6.1-sol":{"input":2,"cache_write":2.5,"cached_input":0.1,"output":10}}'
    )
    # Optional Gamma backend. An empty key hides the option. Set the key in the server environment, never in git.
    gamma_api_key: str = ""
    gamma_api_url: str = "https://public-api.gamma.app/v1.0"
    gamma_theme_id: str = ""

    # --- Limits -------------------------------------------------------------
    max_extracted_characters: int = 2_000_000
    max_ocr_pages: int = 30
    # Pages or slides whose pictures (diagrams, charts, tables, code) are read per file, per go.
    max_figure_pages: int = 60

    # Files one reading job reads at the same time.
    max_files_read_at_once: int = 2

    # --- Slides (see app/services/slides.py) ----------------------------------
    # The slides that show more than their words are shown to the AI as images as it writes the exam,
    # rendered this many pixels on their longer side (a dense table stays legible; about 1,100 tokens each).
    slide_image_side: int = 1280

    # Question-writing calls one exam runs at once. More calls write fewer questions each, so the exam is
    # ready sooner (each call re-reads the shared context, so it costs a little more). Lower it when many
    # professors generate at the same time and OpenAI's per-minute limits are reached.
    max_concurrent_generation_calls: int = 6
    # Seconds a job's first question-writing call runs alone, so the others read its instructions and exam
    # context from OpenAI's prompt cache (sent at the same instant, most miss it). Measured: 2 s was enough.
    generation_cache_head_start_seconds: float = Field(default=2.0, ge=0, le=30)

    # --- Spending and load controls (see app/core/limits.py) -----------------------
    # Requests that may start AI work (any call other than a read that reaches the AI), per professor,
    # in each window. Generous for a person; it stops a script or a stuck page from multiplying cost.
    ai_requests_per_window: int = Field(default=60, ge=1)
    ai_request_window_seconds: int = Field(default=300, ge=1)
    # Background AI jobs one professor may have running at once, over all their assessments. Steps a
    # job starts itself (an exam's other versions after its questions) don't count against it.
    max_running_jobs_per_professor: int = Field(default=4, ge=1)
    # OpenAI requests this server makes at once, for everyone together; the others wait their turn.
    max_concurrent_ai_requests: int = Field(default=32, ge=1)

    # --- Logs ------------------------------------------------------------------------
    # A file that also gets ProfPilot's own log lines (each AI call's model, tokens and seconds, each job's
    # outcome; never prompts, files or answers), e.g. "logs/profpilot.log". Unset: the console only.
    log_file: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @cached_property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @cached_property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_issuer}/.well-known/jwks.json"

    @property
    def is_supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_publishable_key)

    @property
    def is_openai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.get_secret_value())


settings = Settings()
