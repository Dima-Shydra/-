class DomainError(Exception):
    """Базовое исключение доменного слоя."""


class InvalidEntityError(DomainError):
    """Нарушен инвариант или некорректные данные сущности."""


class BookNotAvailableError(DomainError):
    """Книга уже выдана и недоступна для новой выдачи."""


class BookNotLoanedError(DomainError):
    """Книга не числится выданной и не может быть возвращена."""


class LoanAlreadyReturnedError(DomainError):
    """Выдача уже закрыта (книга возвращена)."""
