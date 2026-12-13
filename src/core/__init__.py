"""Core business logic and external service integrations for DnD Scribe."""

from src.core.audio_converter import (
    DEFAULT_AUDIO_BITRATE,
    SUPPORTED_AUDIO_EXTENSIONS,
    AudioConverter,
    is_supported_audio_file,
)
from src.core.config_manager import (
    AppConfig,
    CampaignPreset,
    ConfigManager,
    PartyMember,
    SecretRedactingFilter,
    mask_api_key,
    redact_secret,
)
from src.core.exceptions import (
    AudioConversionError,
    AuthenticationError,
    ConfigurationError,
    DnDScribeError,
    GeminiError,
    GeminiServiceError,
    PipelineCancelledError,
    RateLimitError,
)
from src.core.gemini_client import GeminiClient, ModelInfo, UploadedFileInfo
from src.core.pipeline import (
    BatchSummary,
    FileResult,
    PipelineStage,
    ProgressEvent,
    TranscriptionPipeline,
    discover_audio_files,
    get_output_markdown_path,
)
from src.core.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    PARTY_INFO_PLACEHOLDER,
    format_party_info,
    render_system_prompt,
)

__all__ = [
    "AppConfig",
    "AudioConversionError",
    "AudioConverter",
    "AuthenticationError",
    "BatchSummary",
    "CampaignPreset",
    "ConfigManager",
    "ConfigurationError",
    "DEFAULT_AUDIO_BITRATE",
    "DEFAULT_SYSTEM_PROMPT",
    "DnDScribeError",
    "FileResult",
    "GeminiClient",
    "GeminiError",
    "GeminiServiceError",
    "ModelInfo",
    "PARTY_INFO_PLACEHOLDER",
    "PartyMember",
    "PipelineCancelledError",
    "PipelineStage",
    "ProgressEvent",
    "RateLimitError",
    "SUPPORTED_AUDIO_EXTENSIONS",
    "SecretRedactingFilter",
    "TranscriptionPipeline",
    "UploadedFileInfo",
    "discover_audio_files",
    "format_party_info",
    "get_output_markdown_path",
    "is_supported_audio_file",
    "mask_api_key",
    "redact_secret",
    "render_system_prompt",
]
