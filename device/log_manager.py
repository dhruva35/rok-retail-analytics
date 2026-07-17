"""
ROK Retail Analytics — Centralized Logging Utility

Provides a simple Logger class for consistent file-based logging
across all device-side and server-side components.

Usage:
    from device.log_manager import Logger
    log_obj = Logger(log_dir="/tmp/logs", log_file="my_service.log", name="my_service")
    log_obj.info("Service started")
"""

import logging
import os
from datetime import datetime

class Logger:
    def __init__(self, log_dir="/tmp/logs", log_file=None, name="app"):
        os.makedirs(log_dir, exist_ok=True)
        if log_file is None:
            log_file = datetime.now().strftime("%Y-%m-%d_%H-%M-%S.log")
        log_path = os.path.join(log_dir, log_file)

        # Create a named logger instead of using the root logger
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.INFO)

        # Prevent log propagation to the root logger
        self.logger.propagate = False

        # Clear any existing handlers to avoid duplicate logs
        if self.logger.handlers:
            self.logger.handlers.clear()

        # Create and add a file handler
        file_handler = logging.FileHandler(log_path)
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s',
                                      datefmt='%Y-%m-%d %H:%M:%S')
        file_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)

    def info(self, message):
        self.logger.info(message)

    def warning(self, message):
        self.logger.warning(message)

    def error(self, message):
        self.logger.error(message)

    def critical(self, message):
        self.logger.critical(message)

    def debug(self, message):
        self.logger.debug(message)
