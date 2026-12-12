class ServiceError(Exception):
    """Base class: carries an HTTP status and a user-presentable message."""

    status_code = 500

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class BadRequestError(ServiceError):
    status_code = 400


class ForecastHorizonError(BadRequestError):
    """The requested trip or heatmap extends beyond available forecast dates."""


class GeocodingError(ServiceError):
    status_code = 422


class RoutingError(ServiceError):
    status_code = 502


class WeatherError(ServiceError):
    status_code = 502
