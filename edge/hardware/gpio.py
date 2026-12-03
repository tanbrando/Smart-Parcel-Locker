"""Single import point for RPi.GPIO; `GPIO` is None off the Pi so drivers fall back to mock mode."""
try:
    import RPi.GPIO as GPIO

    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    RPI_AVAILABLE = True
except (ImportError, RuntimeError):
    GPIO = None
    RPI_AVAILABLE = False

__all__ = ["GPIO", "RPI_AVAILABLE"]
