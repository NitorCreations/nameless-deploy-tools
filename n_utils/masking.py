#!/usr/bin/env python

# Copyright 2026 Nitor Creations Oy
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Keeps secrets that ndt has read out of its own log output"""

import os

MASK = "***"
# Names of the environment variables that contain secrets. Passed on to the next ndt process by
# `ndt load-parameters -e`, since parameters already in the environment are not resolved again.
SECRET_PARAMS_VAR = "NDT_SECRET_PARAMS"
# Shorter secrets are only masked when they are the whole value. Replacing them inside
# other text would garble the output without hiding anything.
MIN_SUBSTRING_LENGTH = 4

_secrets = set()


def register_secret(value):
    """Mask the value in everything that is logged from now on"""
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return
    if isinstance(value, dict):
        for item in value.values():
            register_secret(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            register_secret(item)
    elif isinstance(value, str) and value.strip():
        _secrets.add(value)
        # Parameter values are stripped and files often end in a newline
        _secrets.add(value.strip())


def register_environment_secrets():
    """Register the secrets an earlier ndt process resolved into the environment"""
    for name in os.environ.get(SECRET_PARAMS_VAR, "").split(","):
        if name and name in os.environ:
            register_secret(os.environ[name])


def mask_text(text):
    if text in _secrets:
        return MASK
    # Longest first so that a secret containing another one is masked completely
    for secret in sorted(_secrets, key=len, reverse=True):
        if len(secret) >= MIN_SUBSTRING_LENGTH:
            text = text.replace(secret, MASK)
    return text


def mask_data(data):
    """Return a copy of the data structure with secrets masked. Do this before serializing,
    since escaping and syntax highlighting change how a secret looks in the output."""
    if isinstance(data, str):
        return mask_text(data)
    if isinstance(data, bytes):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        masked = mask_text(text)
        return data if masked == text else masked
    if isinstance(data, dict):
        masked = data.copy()
        masked.clear()
        for key, value in data.items():
            masked[mask_text(key) if isinstance(key, str) else key] = mask_data(value)
        return masked
    if isinstance(data, (list, tuple)):
        return [mask_data(item) for item in data]
    return data


def secret_names(parameters):
    """Names of the parameters whose value contains a secret"""
    return sorted(name for name, value in parameters.items() if mask_data(value) != value)
