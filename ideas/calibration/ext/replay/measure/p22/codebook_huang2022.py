"""SCMA codebook collection S1-S6 (K=4, J=6, M=4), MED 1.30, transcribed from Appendix C of
C. Huang, B. Su, T. Lin, Y. Huang, "Downlink SCMA codebook design with low error rate by maximizing
minimum Euclidean distance of superimposed codewords", IEEE TVT 2022 (arXiv:2101.03355v4, p. 14).
This is ref. [31] of the pool-22 paper. Each entry: (nonzero resource rows, 2x4 values; column = codeword).
"""
import numpy as np

_RAW = {
    1: ((0, 1), [[-0.4969 - 0.0000j, -0.5790 - 0.0043j, 0.5790 + 0.0043j, 0.4969 + 0.0000j],
                 [0.2516 + 0.8044j, -0.7819 - 0.3102j, 0.7819 + 0.3102j, -0.2516 - 0.8044j]]),
    2: ((2, 3), [[0.3036 - 0.2955j, 0.7086 - 0.5300j, -0.7086 + 0.5300j, -0.3036 + 0.2955j],
                 [0.6048 + 0.7008j, -0.3028 - 0.2982j, 0.3028 + 0.2982j, -0.6048 - 0.7008j]]),
    3: ((0, 2), [[0.1787 - 0.7137j, 0.8996 - 0.3570j, -0.8996 + 0.3570j, -0.1787 + 0.7137j],
                 [-0.5264 - 0.0696j, 0.4898 - 0.0103j, -0.4898 + 0.0103j, 0.5264 + 0.0696j]]),
    4: ((1, 3), [[-0.5491 + 0.0077j, 0.5034 + 0.0712j, -0.5034 - 0.0712j, 0.5491 - 0.0077j],
                 [0.3049 - 0.8077j, 0.7996 - 0.2351j, -0.7996 + 0.2351j, -0.3049 + 0.8077j]]),
    5: ((0, 3), [[0.2927 + 0.8221j, -0.7798 - 0.2581j, 0.7798 + 0.2581j, -0.2927 - 0.8221j],
                 [-0.5292 - 0.0245j, -0.5316 - 0.0226j, 0.5316 + 0.0226j, 0.5292 + 0.0245j]]),
    6: ((1, 2), [[0.4950 - 0.4726j, 0.5690 - 0.5140j, -0.5690 + 0.5140j, -0.4950 + 0.4726j],
                 [0.4539 + 0.5691j, -0.4126 - 0.4934j, 0.4126 + 0.4934j, -0.4539 - 0.5691j]]),
}


def codebooks():
    """(J=6, K=4, M=4) complex array."""
    cb = np.zeros((6, 4, 4), complex)
    for j, (rows, vals) in _RAW.items():
        cb[j - 1, list(rows), :] = np.array(vals)
    return cb
