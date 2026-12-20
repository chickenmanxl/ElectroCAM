// Jacobi-preconditioned CG on compact wet cells. Missing faces use the
// zero sentinel at index n. Fixed blocks keep dot products in the same
// order for all thread counts, including serial execution.
#include <math.h>
#include <omp.h>
#include <stdint.h>
#include <stdlib.h>

enum { BLOCK = 1024 };
static inline double apply(int i, const int32_t (*adj)[6], const double *diag,
                           const double *x) {
    const int32_t *a = adj[i];
    return diag[i]*x[i] - (x[a[0]] + x[a[1]] + x[a[2]] +
                            x[a[3]] + x[a[4]] + x[a[5]]);
}

static double sum(const double *values, int n) {
    double s = 0;
    for (int i = 0; i < n; ++i) s += values[i];
    return s;
}

int pcg(int n, const int32_t (*adj)[6], const double *diag, const double *b,
        double *x, int threads, int maxiter, double tol, int *used) {
    int blocks = (n + BLOCK - 1)/BLOCK;
    double *r = calloc(3*(size_t)n + 1 + 2*blocks, sizeof(double));
    if (!r) return -2;
    double *ap = r+n, *p = ap+n, *dots = p+n+1, *norms = dots+blocks;
    int iterations = 0, stop = 0;
    double alpha = 0, beta = 0, rho = 0, limit = 0;
    #pragma omp parallel num_threads(threads) if(threads > 1)
    {
        #pragma omp for schedule(static)
        for (int k = 0; k < blocks; ++k) {
            double norm = 0, dot = 0;
            int end = (k+1)*BLOCK < n ? (k+1)*BLOCK : n;
            for (int i = k*BLOCK; i < end; ++i) {
                r[i] = b[i] - apply(i, adj, diag, x);
                p[i] = r[i]/diag[i];
                norm += b[i]*b[i];
                dot += r[i]*p[i];
            }
            norms[k] = norm;
            dots[k] = dot;
        }
        #pragma omp single
        {
            *used = omp_get_num_threads();
            limit = tol*tol*sum(norms, blocks);
            rho = sum(dots, blocks);
            // Also allow an already converged warm start.
            double rr = 0;
            for (int i = 0; i < n; ++i) rr += r[i]*r[i];
            stop = rr <= limit;
        }
        while (!stop) {
            #pragma omp for schedule(static)
            for (int k = 0; k < blocks; ++k) {
                double dot = 0;
                int end = (k+1)*BLOCK < n ? (k+1)*BLOCK : n;
                for (int i = k*BLOCK; i < end; ++i) {
                    ap[i] = apply(i, adj, diag, p);
                    dot += p[i]*ap[i];
                }
                dots[k] = dot;
            }
            #pragma omp single
            {
                double d = sum(dots, blocks);
                if (!(d > 0) || !isfinite(d)) stop = -1;
                else alpha = rho/d;
            }
            if (stop) break;
            #pragma omp for schedule(static)
            for (int k = 0; k < blocks; ++k) {
                double norm = 0, dot = 0;
                int end = (k+1)*BLOCK < n ? (k+1)*BLOCK : n;
                for (int i = k*BLOCK; i < end; ++i) {
                    x[i] += alpha*p[i];
                    r[i] -= alpha*ap[i];
                    norm += r[i]*r[i];
                    dot += r[i]*(r[i]/diag[i]);
                }
                norms[k] = norm;
                dots[k] = dot;
            }
            #pragma omp single
            {
                ++iterations;
                double next = sum(dots, blocks);
                beta = next/rho;
                rho = next;
                if (sum(norms, blocks) <= limit) stop = 1;
                else if (iterations >= maxiter || !isfinite(beta)) stop = -1;
            }
            if (stop) break;
            #pragma omp for schedule(static)
            for (int i = 0; i < n; ++i) p[i] = r[i]/diag[i] + beta*p[i];
        }
    }
    free(r);
    return stop < 0 ? -1 : iterations;
}
