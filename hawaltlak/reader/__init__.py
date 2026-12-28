"""Reads InstaPay transfer screenshots."""
from .reader import read_file, read_image
from .result import Payment

__all__ = ["read_file", "read_image", "Payment"]
