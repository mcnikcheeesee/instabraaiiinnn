class InstaFlowError(Exception):
    """Expected pipeline failure. Shown to the user without a traceback."""


class EmptyDownloadError(InstaFlowError):
    """gallery-dl and yt-dlp both returned no media file."""


class IncompleteSourceError(InstaFlowError):
    """Caption, creator, and file are all missing. No note is written."""


class EnrichmentError(InstaFlowError):
    """Gemini or the transcript fallback could not structure the post."""


class NotFoundError(InstaFlowError):
    """No saved note for this shortcode."""
