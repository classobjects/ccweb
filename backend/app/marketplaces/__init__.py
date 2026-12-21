# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace listings: one item offered on the store and connected marketplaces.

`notices` is imported here so that its hook -- the owner's mail when a
connection is signed out -- is in place before any of this package's code
can sign one out.
"""

from . import notices

__all__ = ["notices"]
