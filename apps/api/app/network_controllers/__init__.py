"""Wireless controller integrations (TP-Link Omada today, others later).

Layout mirrors app/payment_gateways/: `base` defines the adapter contract,
`catalog` says honestly what each vendor can do TODAY, `url_safety` is
the SSRF guard every controller URL must pass before any connection, and
one module per vendor implements the contract.
"""
