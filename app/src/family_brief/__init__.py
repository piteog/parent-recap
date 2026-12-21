from . import local_only

__version__ = "0.1.0"

local_only.install()  # before anything else of the program can open a connection
