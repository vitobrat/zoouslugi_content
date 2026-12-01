"""Failures expressed in the creation language."""


class DomainError(Exception):
    """A creation invariant was violated."""


class ConflictError(DomainError):
    """The requested operation conflicts with accepted work."""


class NotFoundError(DomainError):
    """The requested content or artifact does not exist."""


class InvalidBriefError(DomainError):
    """The user's brief cannot be accepted."""


class InvalidAttachmentError(DomainError):
    """An uploaded attachment is not acceptable."""


class InputTooLargeError(DomainError):
    """The combined attachments exceed the upload allowance."""
