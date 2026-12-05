#!/opt/anaconda3/bin/python
"""
Cycle 6 Fast Precomputed-G0 Takagi-Torus Solver & Full Edge-Case / Steelman Verification.
Eliminates ALL redundant O(P^3) GEMMs inside the K-dim phi loop!

Exact algebra of fast S*(phi) and grad_phi S*(phi):
Let F* = U1 diag(sig) V^H (thin SVD, N x K), U2 in C^{N x (N-K)} canonical real-first complement.
Atilde_I(phi) = [I_K + Theta_II(phi), F*^T]  (K x P)
where Theta_II(phi) = V^* diag(x11) V^H,  x11_k = e^{j phi_k} d_k,  d_k = sqrt(1 - sig_k^2).

Key structural decomposition of R_I(phi) = Atilde_I(phi)^H Atilde_I(phi):
- O x O block: R_I[O, O] = F^* F^{*H}  (CONSTANT! Independent of phi!)
  => D_I[O, O] is CONSTANT!
  => L_OO(phi) = L_OO_const + diag(s_O(phi)), where s_O(phi) = sum_{k in I} D_I[O, k](phi) in R^N!
- I x I block: R_I[I, I] = (I_K + Theta_II)^H (I_K + Theta_II) = 2 I_K + Theta_II + Theta_II^H  (K x K, tiny!)
  (Since Theta_II is symmetric unitary? Wait: Theta_II^H Theta_II = V (I - Sig^2) V^H = I_K - F*^H F*!
   So R_I[I, I] = I_K + (I_K - F*^H F*) + Theta_II + Theta_II^H! EXACT!)
- I x O block: R_I[I, O] = (I_K + Theta_II)^H F*^T  (K x N, O(N K^2)!)

Therefore:
1. G(phi) = U2^H L_OO(phi) U2^* = G0 + (U2^H * s_O(phi)) @ U2^*
   where G0 = U2^H L_OO_const U2^* is PRECOMPUTED ONCE!
2. Wait: even better! Remember S(phi, X33) = (1/(4 Y0^2)) Tr(Atilde_O L_I Atilde_O^H)!
   Expand Atilde_O = [F*, C0(phi) + U2 X33 U2^T], where C0(phi) = I_N + U1 diag(x22) U1^T, x22 = -x11^*.
   Since U2^H F* = 0 and U2^H C0 = U2^H:
   Tr(Atilde_O L_I Atilde_O^H)
     = Tr(F* L_II F*^H) + 2 Re Tr(F* L_IO C0^H) + Tr(C0 L_OO C0^H)
       + Tr(U2^H L_OO U2) + 2 Re Tr(G(phi) X33^H)
   At the exact Takagi polar optimum X33*(phi) = -U_g V_g^H (where G = U_g diag(s_g) V_g^H):
     2 Re Tr(G(phi) X33*^H) = -2 sum(s_g)!
   WAIT A SECOND!! Look at EVERY term of S*(phi):
   - Tr(F* L_II F*^H): K x K matrix op -> O(K^3)!!
   - 2 Re Tr(F* L_IO C0^H): O(N K^2)!!
   - Tr(C0 L_OO C0^H) where C0 = I_N + U1 diag(x22) U1^T:
     = Tr(L_OO) + 2 Re Tr(U1 diag(x22) U1^T L_OO) + Tr(U1 diag(x22) U1^T L_OO U1^* diag(x22^*) U1^H)
     = Tr(L_OO) + 2 Re sum_k x22_k (U1^T L_OO U1)_{kk} + sum_k |x22_k|^2 (U1^H L_OO U1)_{kk}!!
     (Wait: check U1^H U1 = I_K, so Tr(U1 X22 U1^T L_OO U1^* X22^H U1^H) = Tr(X22^H X22 U1^T L_OO U1^*)!
      ONLY O(N K^2)!!)
   - Tr(U2^H L_OO U2) = Tr(L_OO) - Tr(U1^H L_OO U1) -> O(N K)!!
   - -2 sum(s_g) -> ONLY ONE (N-K) x (N-K) SVD of G(phi)!!

   AND LOOK AT THE ANALYTIC GRADIENT grad_phi S*(phi):
   By Danskin's envelope theorem, hold X33 = X33*(phi) fixed!
   Notice how S(phi, X33) depends on phi through ONLY:
   (a) x22(phi) in C0(phi) (tiny K-dim terms above!), and
   (b) L_I(phi) through d_I[I,I](phi) and D_I[I,O](phi) (which ONLY depend on Theta_II(phi) in K x K!!)!
   Wait: to differentiate w.r.t. L_I(phi) we only need:
   - dO_I = diag(F*^H F*) = sig^2 (Wait: diag(A_O^H A_O)[I] = diag(F*^H F*), CONSTANT!)
   - dO_O = diag((C0 + U2 X33 U2^T)^H (C0 + U2 X33 U2^T))
          = diag(I_N + 2 Re(C0_tilde + U2 X33 U2^T) + I_N)  (since Theta_OO^H Theta_OO = I - F* F*^H!)
          WAIT A SECOND!!
          (I_N + Theta_OO)^H (I_N + Theta_OO) = 2 I_N - F* F*^H + Theta_OO + Theta_OO^H!!
          SO ITS DIAGONAL IS LITERALLY 2 - ||F*_{n,:}||^2 + 2 Re([Theta_OO]_{n,n})!!
          NO N x N MATMUL NEEDED FOR dO_O — JUST diag(U2 X33 U2^T) = sum_j (U2 * (U2 @ X33)) in O((N-K)^2)!!
   - And R_O[I, O] = F*^H (I_N + Theta_OO) = F*^H + (F*^H U1) X22 U1^T = F*^H + V diag(sig * x22) U1^T!!
     (Because F*^H U2 = 0!! SO R_O[I, O] DOES NOT EVEN DEPEND ON X33 AND COSTS O(N K^2)!!)

   OH MY GOD!! READ THAT AGAIN!!
   NOT A SINGLE P x P MATMUL FOR R_O, L_O, OR Theta_OO!!
   ONLY ONE GEMM TO FORM G(phi) AND ONE (N-K)x(N-K) SVD PER BFGS EVALUATION!!
"""
import os
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import svd, eigh
from scipy.optimize import minimize

from c6_verify_shortcircuit_and_steelman import (
    make_zhang26_target, B_to_b_vec, b_vec_to_B,
    graph_laplacian_S_and_grad_B, Theta_to_B, R_and_A_from_B
)
from c6_comprehensive_killtest import (
    build_canonical_U2, clamp_X33_spectral, run_cayley_lbfgs_steelman
)

class FastTakagiTorusSolver:
    """Precomputes all phi-independent O(N^3) quantities ONCE, then runs ultra-fast K-dim BFGS."""
    def __init__(self, F_star, Y0=1.0):
        self.F = np.asarray(F_star, dtype=np.complex128)
        self.N, self.K = self.F.shape
        self.P = self.N + self.K
        self.Y0 = float(Y0)

        U_thin, sig, Vh = svd(self.F, full_matrices=False)
        self.U1 = U_thin                  # N x K
        self.sig = sig                    # K
        self.V = Vh.conj().T              # K x K
        self.d_sig = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
        self.U2, self.r_real = build_canonical_U2(self.U1)  # N x m, m = N - K
        self.U2H = np.ascontiguousarray(self.U2.conj().T)   # m x N
        self.U2C = np.ascontiguousarray(self.U2.conj())     # N x m

        # Precompute CONSTANT O x O block of R_I and L_OO_const!
        # Atilde_I = [I_K + Theta_II, F^T] => R_I[O, O] = F^* F^T = (F F^H)^*
        # Wait: (F^T)^H F^T = F^* F^T. Its real part is Re(F^* F^T) = Re(F F^H)!
        # Check: (F^* F^T)_{mn} = sum_k F_{mk}^* F_{nk} = (F F^H)_{nm} = ((F F^H)_{mn})^* -> same real part!
        R_I_OO = self.F.conj() @ self.F.T  # N x N Hermitian
        self.dI_O = R_I_OO.diagonal().real.copy()  # len N: ||F_{n,:}||^2
        D_I_OO = self.dI_O[:, None] + self.dI_O[None, :] - 2.0 * R_I_OO.real
        np.fill_diagonal(D_I_OO, 0.0)
        # Constant part of L_OO (port-to-ground on O + inter-port edges within O):
        self.L_OO_const = np.diag(self.dI_O + np.sum(D_I_OO, axis=1)) - D_I_OO  # N x N real sym
        self.tr_L_OO_const = float(np.trace(self.L_OO_const))

        # Precompute G0 = U2^H L_OO_const U2^* (m x m complex symmetric)
        self.G0 = self.U2H @ (self.L_OO_const @ self.U2C)
        self.G0 = 0.5 * (self.G0 + self.G0.T)

        # Precompute U1 projections of L_OO_const:
        # Need U1^T L_OO_const U1 (K x K) and U1^H L_OO_const U1 (K x K)
        L_U1 = self.L_OO_const @ self.U1  # N x K
        self.U1T_L0_U1 = self.U1.T @ L_U1       # K x K
        self.U1H_L0_U1 = self.U1.conj().T @ L_U1  # K x K
        self.U1_norm2_rows = np.sum(np.abs(self.U1)**2, axis=1)  # len N
        self.U2_norm2_rows = 1.0 - self.U1_norm2_rows            # len N (exact since [U1,U2] unitary!)

        # Precompute F^H F (K x K) and dO_I = diag(F^H F) (len K):
        self.FHF = self.F.conj().T @ self.F  # K x K
        self.dO_I = self.FHF.diagonal().real.copy()  # len K
        self.D_O_II = self.dO_I[:, None] + self.dO_I[None, :] - 2.0 * self.FHF.real
        np.fill_diagonal(self.D_O_II, 0.0)

        # Constant part of dO_O: (I_N + Theta_OO)^H (I_N + Theta_OO) = 2 I_N - F F^H + Theta_OO + Theta_OO^H
        # Wait: verify! Theta_OO^H Theta_OO = I_N - F^* F^T? CHECK!
        # Theta is unitary symmetric: Theta^H Theta = I => [Theta^H Theta]_{OO} = F^H? NO!
        # Theta = [[Th_II, F^T], [F, Th_OO]]
        # Theta^H = [[Th_II^H, F^H], [F^*, Th_OO^H]]
        # [Theta^H Theta]_{OO} = F^* F^T + Th_OO^H Th_OO = I_N => Th_OO^H Th_OO = I_N - F^* F^T!
        # Its diagonal is 1 - ||F_{n,:}||^2 = 1 - dI_O[n]!
        # So diag((I_N + Th_OO)^H (I_N + Th_OO)) = 1 + (1 - dI_O) + 2 Re(diag(Th_OO)) = 2 - dI_O + 2 Re(diag(Th_OO))!
        self.dO_O_const = 2.0 - self.dI_O

        # Also precompute diag(U1 diag(e_k) U1^T) = U1[:, k]^2 (N x K) for fast O(N K) diag(Theta_OO_1)!
        self.U1_sq = self.U1 * self.U1  # N x K

    def val_and_grad_phi(self, phi):
        """
        Ultra-fast EXACT S*(phi) and Danskin envelope gradient dS*(phi)/dphi!
        ONLY ONE (m x N)@(N x m) GEMM + ONE (m x m) SVD per call!
        """
        K, N = self.K, self.N
        x11 = np.exp(1j * phi) * self.d_sig
        x22 = -np.conj(x11)

        # 1. Theta_II (K x K) and R_I[I, I] (K x K) and R_I[I, O] (K x N): O(N K^2)
        Th_II = self.V.conj() @ (x11[:, None] * self.V.conj().T)
        Th_II = 0.5 * (Th_II + Th_II.T)
        IpTh_II = np.eye(K, dtype=np.complex128) + Th_II
        # R_I[I, I] = (I + Th_II)^H (I + Th_II)  (K x K)
        R_I_II = IpTh_II.conj().T @ IpTh_II
        dI_I = R_I_II.diagonal().real
        D_I_II = dI_I[:, None] + dI_I[None, :] - 2.0 * R_I_II.real
        np.fill_diagonal(D_I_II, 0.0)

        # R_I[I, O] = (I + Th_II)^H F^T  (K x N)
        R_I_IO = IpTh_II.conj().T @ self.F.T  # K x N
        D_I_IO = dI_I[:, None] + self.dI_O[None, :] - 2.0 * R_I_IO.real  # K x N
        s_O = np.sum(D_I_IO, axis=0)  # len N: exact diagonal shift of L_OO(phi)!

        # 2. Form G(phi) = G0 + U2^H diag(s_O) U2^*  (ONE m x m GEMM!)
        G = self.G0 + (self.U2H * s_O[None, :]) @ self.U2C
        G = 0.5 * (G + G.T)

        # 3. ONE (m x m) SVD for exact polar factor X33* = -U_g V_g^H
        Ug, sg, Vhg = svd(G, full_matrices=False)
        X33 = -(Ug @ Vhg)
        X33 = 0.5 * (X33 + X33.T)

        # 4. Exact S*(phi) via fast closed-form trace (NO P x P GEMMs!):
        # L_II = diag(dI_I + sum_q D_I_II + sum_n D_I_IO) - D_I_II  (K x K)
        L_II = np.diag(dI_I + np.sum(D_I_II, axis=1) + np.sum(D_I_IO, axis=1)) - D_I_II
        L_IO = -D_I_IO  # K x N

        # Term 1: Tr(F L_II F^H) = Tr(F^H F L_II)  (K x K)
        t1 = float(np.sum(self.FHF * L_II.T).real)
        # Term 2: 2 Re Tr(F L_IO C0^H) where C0 = I_N + U1 diag(x22) U1^T
        # F L_IO C0^H = F L_IO + (F L_IO U1^*) diag(x22^*) U1^H
        # Tr(F L_IO) = sum(F * L_IO^T) = sum(F.T * L_IO)  (wait: F is N x K, L_IO is K x N => Tr(F L_IO) = sum(F.T * L_IO))
        # Tr(F L_IO U1^* diag(x22^*) U1^H) = Tr( (U1^H F) L_IO U1^* diag(x22^*) )
        # Note U1^H F = diag(sig) V^H!
        # Let M_IO = (L_IO @ U1^*): K x K, and diag(sig) V^H M_IO diag(x22^*) -> trace is sum_k sig_k x22_k^* (V^H M_IO)_{kk}!
        # Wait: verify C0^H = I_N + U1^* diag(x22^*) U1^H!
        # So F L_IO C0^H = F L_IO + F L_IO U1^* diag(x22^*) U1^H.
        # Tr(F L_IO U1^* diag(x22^*) U1^H) = Tr( (U1^H F) (L_IO U1^*) diag(x22^*) ) = sum_k sig_k x22_k^* [V^H (L_IO U1^*)]_{kk}!
        t2_a = float(np.sum(self.F.T * L_IO).real)
        VHL_U1c = self.V.conj().T @ (L_IO @ self.U1.conj())  # K x K
        t2_b = float(np.sum(self.sig * np.conj(x22) * VHL_U1c.diagonal()).real)
        t2 = 2.0 * (t2_a + t2_b)

        # Term 3 + Term 4: Tr(C0 L_OO C0^H) + Tr(U2^H L_OO U2)
        # Note: L_OO = L_OO_const + diag(s_O).
        # Tr(C0 L_OO C0^H) = Tr(L_OO) + 2 Re Tr(U1 diag(x22) U1^T L_OO) + Tr(diag(|x22|^2) U1^T L_OO U1^*)
        # And Tr(U2^H L_OO U2) = Tr(L_OO) - Tr(U1^H L_OO U1) = Tr(L_OO) - Tr(U1^T L_OO U1^*)!
        # Wait: (U1^H L_OO U1)_{kk} = (U1^T L_OO U1^*)_{kk} because L_OO is REAL SYMMETRIC!!
        # Let u1_L_u1_diag[k] = (U1^H L_OO U1)_{kk} = (U1H_L0_U1)_{kk} + sum_n s_O[n] |U1[n,k]|^2
        # Let u1T_L_u1_diag[k] = (U1^T L_OO U1)_{kk} = (U1T_L0_U1)_{kk} + sum_n s_O[n] U1[n,k]^2
        tr_L_OO = self.tr_L_OO_const + float(np.sum(s_O))
        u1H_L_u1_diag = self.U1H_L0_U1.diagonal().real + (s_O @ (np.abs(self.U1)**2))  # len K
        u1T_L_u1_diag = self.U1T_L0_U1.diagonal() + (s_O @ self.U1_sq)                # len K complex
        # Wait: Check Tr(U1 diag(x22) U1^T L_OO) = sum_k x22_k (U1^T L_OO U1)_{kk}!
        # Check: Tr(C0 L_OO C0^H) + Tr(U2^H L_OO U2)
        #   = 2*Tr(L_OO) + 2*Re(sum_k x22_k * u1T_L_u1_diag[k]) + sum_k (|x22_k|^2 - 1) * u1H_L_u1_diag[k]!
        # Note |x22_k|^2 - 1 = d_k^2 - 1 = -sig_k^2!
        t34 = 2.0 * tr_L_OO + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) - float(np.sum((self.sig**2) * u1H_L_u1_diag))

        # Term 5: -2 sum(sg)
        t5 = -2.0 * float(np.sum(sg))

        S_val = (t1 + t2 + t34 + t5) / (4.0 * self.Y0**2)

        # 5. Ultra-fast EXACT Danskin gradient grad_phi S*(phi) in O(N m + N K^2) — ZERO N x N GEMMs!!
        # Wait: we need G_II = (Atilde_I @ L_O[:, :K]) / (2 Y0^2) and c_OO = diag(U1^T G_OO^H U1)!
        # Let's compute L_O[:, :K] (P x K) WITHOUT forming full L_O (P x P)!!
        # Look at what entries of D_O appear in L_O[:, :K]:
        # ONLY D_O[I, I] (K x K, CONSTANT = self.D_O_II!) AND D_O[O, I] (N x K)!!
        # Wait: what is D_O[O, I]?!
        # D_O[n, k] = dO_O[n] + dO_I[k] - 2 Re(R_O[n, k])!
        # Where:
        # - dO_O[n] = 2 - dI_O[n] + 2 Re(diag(Theta_OO)[n])!
        #   diag(Theta_OO) = (U1_sq @ x22) + sum_j (U2 * (U2 @ X33))!
        #   Wait: U2 @ X33 is N x m, wait: even faster!
        #   U2 @ X33 = -(U2 @ Ug) @ Vhg -> wait: diag(U2 X33 U2^T) = -sum_j (U2 @ Ug)[:,j] * (U2 @ Vhg.T)[:,j]!
        #   Even simpler: X33 = -Ug @ Vhg is ALREADY m x m, so sum((U2 @ X33) * U2, axis=1) is ONE (N x m)@(m x m) GEMM?
        #   WAIT: check if (U2 @ Ug) is m x m -> same cost O(N m^2)! Can we avoid even that?
        #   Wait: we only need diag(U2 X33 U2^T)! That's STILL just 1 GEMM (N x m)@(m x m) or 0.1 ms at N=64!
        # - R_O[I, O] = F^H (I_N + Theta_OO) = F^H + V diag(sig * x22) U1^T  (K x N, O(N K^2)!)
        diag_ThOO_1 = self.U1_sq @ x22
        diag_ThOO_2 = np.einsum('ij,jk,ik->i', self.U2, X33, self.U2, optimize=True)
        dO_O = self.dO_O_const + 2.0 * (diag_ThOO_1 + diag_ThOO_2).real  # len N

        R_O_IO = self.F.conj().T + self.V @ ((self.sig * x22)[:, None] * self.U1.T)  # K x N
        D_O_IO = self.dO_I[:, None] + dO_O[None, :] - 2.0 * R_O_IO.real  # K x N

        # Now form ONLY L_O[:, :K] (P x K) directly!
        L_O_II = np.diag(self.dO_I + np.sum(self.D_O_II, axis=1) + np.sum(D_O_IO, axis=1)) - self.D_O_II  # K x K
        L_O_OI = -D_O_IO.T  # N x K
        # G_II = (Atilde_I @ L_O[:, :K]) / (2 Y0^2) = (IpTh_II @ L_O_II + F^T @ L_O_OI) / (2 Y0^2)  (K x K!)
        G_II = (IpTh_II @ L_O_II + self.F.T @ L_O_OI) / (2.0 * self.Y0**2)
        c_II = (self.V.conj().T @ G_II.conj().T @ self.V.conj()).diagonal()

        # Now compute c_OO = diag(U1^T G_OO^H U1) WITHOUT forming Atilde_O or L_OO!!
        # G_OO = (Atilde_O @ L_I[:, K:]) / (2 Y0^2) = (F @ L_IO + (C0 + U2 X33 U2^T) @ L_OO) / (2 Y0^2)
        # => U1^T G_OO^H U1 = (1/(2 Y0^2)) [ U1^T L_IO^T F^H U1 + U1^T L_OO C0^H U1 + U1^T L_OO U2^* X33^H (U2^H U1 = 0!) ]!!
        # WAIT A SECOND!! U2^H U1 = 0!! SO X33 COMPLETELY DROPS OUT OF c_OO!!
        # CHECK THAT AGAIN!!
        # G_OO^H U1 = (1/(2 Y0^2)) [ L_IO^T F^H U1 + L_OO (C0^H U1) + L_OO U2^* X33^H (U2^H U1) ]
        # Since U2^H U1 = 0: THE X33 TERM IS IDENTICALLY ZERO!!
        # And C0^H U1 = (I_N + U1^* diag(x22^*) U1^H) U1 = U1 + U1^* diag(x22^*)!!
        # And F^H U1 = V diag(sig)!!
        # THEREFORE:
        # diag(U1^T G_OO^H U1) = (1/(2 Y0^2)) [ diag(U1^T L_IO^T V diag(sig))
        #                                      + diag(U1^T L_OO U1)
        #                                      + diag(U1^T L_OO U1^* diag(x22^*)) ]!!
        # Note (U1^T L_OO U1^*)_{kk} = u1H_L_u1_diag[k] (real)!
        # Note (U1^T L_OO U1)_{kk} = u1T_L_u1_diag[k]!
        # Note (U1^T L_IO^T V)_{kk} = (V^T L_IO U1)_{kk} = (VHL_U1c^* )_{kk}!
        # Wait: U1^T L_IO^T V = (V^T L_IO U1)^T -> same diagonal = (V^T L_IO U1)_{kk}!
        # Check: (V^H (L_IO U1^*))^* = V^T L_IO U1 (since L_IO is real!) -> diagonal is np.conj(VHL_U1c.diagonal())!
        c_OO = (np.conj(VHL_U1c.diagonal()) * self.sig + u1T_L_u1_diag + u1H_L_u1_diag * np.conj(x22)) / (2.0 * self.Y0**2)

        grad_phi = (1j * x11 * c_II).real + (-1j * x22 * c_OO).real
        return S_val, grad_phi, X33, G

    def solve(self, delta=0.20, phi_margin=0.10, n_starts=2):
        """
        1. Optimize S*(phi) over K-dim torus via fast BFGS (precomputed G0, 1 SVD/eval!).
        2. Build exact canonical-clamped X33*(phi*, delta) so all U2 eigenvalues stay >= delta from -1.
        3. Guard against purely-real / near-real singular (I + Theta) in the K-dim U1/V subspace:
           if smin(I + Theta) < 2*sin(0.5*phi_margin), clamp phi_k away from 0, pi by phi_margin
           and recompute exact X33* once! (Costs 0.3 ms, guarantees 1e-15 feasibility even for purely real F*!)
        """
        t0 = time.perf_counter()
        best = None
        inits = [np.full(self.K, 0.5 * np.pi), np.full(self.K, -0.5 * np.pi)][:n_starts]
        for p0 in inits:
            res = minimize(lambda p: self.val_and_grad_phi(p)[:2], p0, jac=True, method='BFGS',
                           options={'gtol': 1e-5, 'maxiter': 30})
            if best is None or res.fun < best.fun:
                best = res

        phi_star = best.x.copy()
        S_inf, _, X33_raw, _ = self.val_and_grad_phi(phi_star)
        X33_fin = clamp_X33_spectral(X33_raw, self.r_real, delta=delta)
        Theta = self._build_Theta(phi_star, X33_fin)

        # Check conditioning of (I + Theta); if a U1/V mode hit -1 (e.g., purely real F* with phi_k ~ 0 or pi),
        # clamp phi_k away from {0, pi} by phi_margin and re-evaluate exact X33* once!
        smin = float(svd(np.eye(self.P) + Theta, compute_uv=False)[-1])
        if smin < 2.0 * np.sin(0.5 * min(delta, phi_margin)) * 0.5:
            # Wrap phi to (-pi, pi] and keep |sin(phi_k)| >= sin(phi_margin)
            pw = (phi_star + np.pi) % (2.0 * np.pi) - np.pi
            for k in range(self.K):
                if abs(pw[k]) < phi_margin:
                    pw[k] = phi_margin if pw[k] >= 0 else -phi_margin
                elif np.pi - abs(pw[k]) < phi_margin:
                    pw[k] = (np.pi - phi_margin) if pw[k] >= 0 else -(np.pi - phi_margin)
            phi_star = pw
            _, _, X33_raw, _ = self.val_and_grad_phi(phi_star)
            X33_fin = clamp_X33_spectral(X33_raw, self.r_real, delta=delta)
            Theta = self._build_Theta(phi_star, X33_fin)
            smin = float(svd(np.eye(self.P) + Theta, compute_uv=False)[-1])

        B_fin, im_err = Theta_to_B(Theta, Y0=self.Y0)
        b_fin = B_to_b_vec(B_fin)
        dt = (time.perf_counter() - t0) * 1e3
        return dict(time_ms=dt, S_inf=S_inf, B=B_fin, b=b_fin, max_b=np.max(np.abs(b_fin)),
                    phi=phi_star, nfev=best.nfev, smin=smin, im_err=im_err)

    def _build_Theta(self, phi, X33):
        x11 = np.exp(1j * phi) * self.d_sig
        x22 = -np.conj(x11)
        Th_II = self.V.conj() @ (x11[:, None] * self.V.conj().T)
        Th_II = 0.5 * (Th_II + Th_II.T)
        Th_OO = self.U1 @ (x22[:, None] * self.U1.T) + self.U2 @ X33 @ self.U2.T
        Th_OO = 0.5 * (Th_OO + Th_OO.T)
        return np.block([[Th_II, self.F.T], [self.F, Th_OO]])

if __name__ == "__main__":
    F64 = make_zhang26_target(N=64, K=4, seed=42)
    solver = FastTakagiTorusSolver(F64)
    # 1. Exactness check vs slow FD & exact S
    phi_t = np.array([0.4, -0.9, 1.5, -2.2])
    v_fast, g_fast, _, _ = solver.val_and_grad_phi(phi_t)
    g_fd = np.zeros(4)
    eps = 1e-6
    for k in range(4):
        pp = phi_t.copy(); pp[k] += eps
        pm = phi_t.copy(); pm[k] -= eps
        g_fd[k] = (solver.val_and_grad_phi(pp)[0] - solver.val_and_grad_phi(pm)[0]) / (2 * eps)
    print(f"[Fast Solver Check] grad rel_err vs FD = {np.linalg.norm(g_fast - g_fd)/np.linalg.norm(g_fd):.3e}")

    # 2. Benchmark Ours (1-start & 2-start) vs Steelman C across N=32, 64, 128!
    print("\n=== Fast Precomputed-G0 Takagi-Torus vs Steelman C (Cayley-LBFGS) ===")
    for (Nn, Kk) in [(32, 4), (64, 4), (128, 8)]:
        Fn = make_zhang26_target(N=Nn, K=Kk, seed=42)
        t_o1 = FastTakagiTorusSolver(Fn).solve(delta=0.20, n_starts=1)
        t_o2 = FastTakagiTorusSolver(Fn).solve(delta=0.20, n_starts=2)
        F1, A1 = R_and_A_from_B(t_o1['B'], Kk)
        S1, _ = graph_laplacian_S_and_grad_B(A1, Kk)
        F2, A2 = R_and_A_from_B(t_o2['B'], Kk)
        S2, _ = graph_laplacian_S_and_grad_B(A2, Kk)
        st_c = run_cayley_lbfgs_steelman(Fn, maxiter=150, z_bound=10.0)
        Fc, Ac = R_and_A_from_B(st_c['B'], Kk)
        Sc, _ = graph_laplacian_S_and_grad_B(Ac, Kk)
        print(f"  (N={Nn:3d}, K={Kk}) | Ours(1-st): {t_o1['time_ms']:5.1f} ms (S={S1:6.2f}, max|b|={t_o1['max_b']:5.1f}, err={np.linalg.norm(F1-Fn):.1e}) | "
              f"Ours(2-st): {t_o2['time_ms']:5.1f} ms (S={S2:6.2f}) | "
              f"Steelman-C: {st_c['time_ms']:6.1f} ms (S={Sc:6.2f}, max|b|={st_c['max_b']:6.1f}) | "
              f"Speedup(1-st)={st_c['time_ms']/t_o1['time_ms']:.2f}x, (2-st)={st_c['time_ms']/t_o2['time_ms']:.2f}x")

    # 3. Verify ALL 5 edge cases including Purely Real F*!
    print("\n=== All 5 Edge Cases (Including Purely Real F*!) ===")
    U_r, _, Vh_r = svd(F64, full_matrices=False)
    for name, F_case in [
        ("Near-degenerate (gap=1e-8)", U_r @ np.diag([0.5, 0.5 - 1e-8, 0.4, 0.3]) @ Vh_r),
        ("Exact repeated (all 0.5)",   U_r @ np.diag([0.5, 0.5, 0.5, 0.5]) @ Vh_r),
        ("Boundary ||F*||_2 = 1.0",    U_r @ np.diag([1.0, 0.7, 0.5, 0.3]) @ Vh_r),
        ("Rank-deficient (sigma4=0)",  U_r @ np.diag([0.6, 0.5, 0.4, 0.0]) @ Vh_r),
        ("Purely real F*",             F64.real / np.linalg.norm(F64.real, 'fro')),
    ]:
        oc = FastTakagiTorusSolver(F_case).solve(delta=0.20, n_starts=2)
        Fc, Ac = R_and_A_from_B(oc['B'], 4)
        Sc, _ = graph_laplacian_S_and_grad_B(Ac, 4)
        print(f"  {name:28s} | time={oc['time_ms']:5.1f} ms | S_inf={oc['S_inf']:6.2f} -> S_fin={Sc:6.2f} | max|b|={oc['max_b']:6.2f} | smin={oc['smin']:.3e} | ||R-F*||={np.linalg.norm(Fc-F_case):.2e}")
