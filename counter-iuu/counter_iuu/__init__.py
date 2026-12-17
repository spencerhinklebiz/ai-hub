"""Counter-IUU fishing vessel intelligence pipeline.

Layer A  (blacklists)  -> who is already listed as IUU   [this starter]
Layer B  (positions)   -> where tracked vessels are       [GFW, needs token]
Layer C  (behaviour)   -> which vessels act like offenders [GFW, needs token]
Ownership              -> who controls the vessels         [enrichment stubs]

Everything in this package is for building a defensible watchlist and evidence
package for referral to enforcement bodies (RFMOs, flag states, INTERPOL NCBs).
It does not touch, probe, or interfere with any vessel system.
"""

__version__ = "0.1.0"
