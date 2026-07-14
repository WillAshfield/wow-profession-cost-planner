"""Small, sanitized exceptions used at application boundaries."""


class ApplicationError(Exception):
    """Base class for expected application failures."""


class ConfigurationError(ApplicationError):
    """The required runtime configuration is missing or invalid."""


class BlizzardError(ApplicationError):
    """Base class for expected Blizzard integration failures."""


class BlizzardAuthenticationError(BlizzardError):
    """Blizzard did not accept the application credentials."""


class BlizzardTimeoutError(BlizzardError):
    """A Blizzard request exceeded its configured timeout."""


class BlizzardInvalidResponseError(BlizzardError):
    """Blizzard returned data that did not match the documented shape."""


class BlizzardUpstreamError(BlizzardError):
    """Blizzard could not successfully serve an API request."""
