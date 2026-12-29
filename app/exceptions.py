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


class ProfessionDataError(ApplicationError):
    """Base class for safe profession catalogue failures."""


class TargetProfessionNotFoundError(ProfessionDataError):
    """The target profession was absent from Blizzard's profession index."""


class AmbiguousTargetProfessionError(ProfessionDataError):
    """Blizzard returned multiple exact matches for the target profession."""


class TargetSkillTierNotFoundError(ProfessionDataError):
    """The target skill tier was absent from the profession document."""


class AmbiguousTargetSkillTierError(ProfessionDataError):
    """Blizzard returned multiple exact matches for the target skill tier."""


class InvalidProfessionDataError(ProfessionDataError):
    """Blizzard profession data could not be safely normalized."""


class RecipeNotInCatalogueError(ProfessionDataError):
    """A recipe does not belong to the target profession catalogue."""


class InvalidSkillGoalError(ApplicationError):
    """A requested skill range is incomplete, reversed or outside the target tier."""
