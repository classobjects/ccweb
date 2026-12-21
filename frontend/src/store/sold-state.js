// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/**
 * Whether a catalog entry has sold: none of it is left to buy. The server
 * says so (`is_sold`), for no stock and for a listing that ended sold alike.
 */
export const isSold = (coin) => coin.is_sold === true
