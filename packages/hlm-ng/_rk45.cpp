// Dormand-Prince RK45 for a single HLM interval. The Python adapter supplies
// the SciPy tableau, local network and a Numba callback for the land rates.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <type_traits>
#include <vector>

namespace hlm {
using std::abs;
using std::int32_t;
using std::max;
using std::min;
using std::size_t;
using Rates = int (*)(const double *, const double *, const double *, const double *, double *);

// Specialize common stage widths so the compiler can unroll the RK sums.
// Width zero keeps arbitrary model sizes on the same algorithm. All buffers
// are private to the call, including when independent divides run concurrently.
template <int Width> struct Work {
    using Vec = std::conditional_t<Width == 0, std::vector<double>, std::array<double, Width>>;
    Vec y, trial, atol, errors, scale, k[7];
    explicit Work(int n) {
        if constexpr (Width == 0) {
            for (auto *v : {&y, &trial, &atol, &errors, &scale})
                v->resize(n);
            for (auto &stage : k)
                stage.resize(n);
        }
    }
};

struct Segment {
    double start, dt, initial;
    std::array<double, 4> c{};
    double at(double t) const {
        const double u = std::clamp((t - start) / dt, 0., 1.);
        return initial + dt * u * (c[0] + u * (c[1] + u * (c[2] + u * c[3])));
    }
};

// Only the integrated export needs a dense history. An adaptive solver
// may query an earlier time after rejecting a trial step.
struct History {
    std::vector<Segment> pieces;
    size_t cursor = 0;
    double exported = 0;
    double at(double t) {
        while (cursor && t < pieces[cursor].start)
            --cursor;
        while (cursor + 1 < pieces.size() && t >= pieces[cursor + 1].start)
            ++cursor;
        return pieces[cursor].at(t);
    }
};

template <int Width> struct Link {
    using Vec = typename Work<Width>::Vec;
    const int ET, LEAK, RUNOFF, Q;
    int size() const { return Width ? Width : Q + 1; }
    Work<Width> &work;
    Rates rates;
    const double *params, *forcing, *geometry;
    double area, factor, power, volume;
    bool bypass, save_history;
    const std::vector<History *> &parents;
    const double *table;
    History &history;

    void rhs(double t, const Vec &y, Vec &out) const {
        if (rates(y.data(), params, forcing, geometry, out.data()) != 1)
            throw std::domain_error("invalid model rates");
        out[Q] = 0.;
        out[RUNOFF] *= area;
        if (!bypass) {
            double upstream = 0;
            for (auto *h : parents)
                upstream += h->at(t);
            double storage = volume + upstream + y[RUNOFF] - y[Q];
            out[Q] = std::pow(factor * max(0., storage), power);
        }
    }

    // Keep the original error budget when an optional leakage rate is
    // identically zero. Dividing by the wider vector length would loosen
    // every tolerance and change step selection even for unchanged models.
    double norm(const Vec &x, const Vec &scale) const {
        double sum = 0;
        for (int i = 0; i < size(); ++i) {
            double r = x[i] / scale[i];
            sum += r * r;
        }
        return std::sqrt(sum / (size() - 1));
    }

    double first_step(double dt, const Vec &y, const Vec &f, const Vec &atol) const {
        auto &scale = work.scale;
        auto &trial = work.trial;
        for (int i = 0; i < size(); ++i)
            scale[i] = atol[i] + 1.e-8 * abs(y[i]);
        const double a = norm(y, scale), b = norm(f, scale);
        const double h = min(dt, (a < 1e-5 || b < 1e-5) ? 1e-6 : .01 * a / b);
        for (int i = 0; i < size(); ++i)
            trial[i] = y[i] + h * f[i];
        auto &change = work.k[1];
        rhs(h, trial, change);
        for (int i = 0; i < size(); ++i)
            change[i] -= f[i];
        const double c = max(b, norm(change, scale) / h);
        const double estimate = c <= 1e-15 ? max(1e-6, 1e-3 * h) : std::pow(.01 / c, .2);
        return min({100 * h, dt, estimate});
    }

    bool integrate(Vec &y, double duration, double limit, double depth_tol) const {
        auto &atol = work.atol;
        auto &next = work.trial;
        auto &k = work.k;
        std::fill(atol.begin(), atol.end(), depth_tol);
        atol[RUNOFF] = atol[Q] = 1e-9;
        rhs(0., y, k[0]);
        double t = 0., h = first_step(duration, y, k[0], atol);
        bool rejected = false;
        // Table rows contain the stage time, seven weights, an error
        // coefficient and four coefficients for dense interpolation.
        for (int attempt = 0; t < duration; ++attempt) {
            const double minimum = 10 * (std::nextafter(t, INFINITY) - t);
            if (attempt >= 2000000 || !std::isfinite(h) || (rejected && h < minimum)) return false;
            const double end = min(duration, t + max(minimum, min(h, limit)));
            h = end - t;
            if (!(h > 0)) return false;
            for (int s = 1; s < 7; ++s) {
                const double *row = table + 13 * s;
                auto &sum = work.errors;
                std::fill(sum.begin(), sum.end(), 0.);
                for (int j = 0; j < s; ++j)
                    for (int i = 0; i < size(); ++i)
                        sum[i] += row[1 + j] * k[j][i];
                for (int i = 0; i < size(); ++i)
                    next[i] = y[i] + h * sum[i];
                rhs(t + row[0] * h, next, k[s]);
            }
            auto &errors = work.errors;
            auto &scale = work.scale;
            for (int i = 0; i < size(); ++i) {
                double delta = 0;
                for (int j = 0; j < 7; ++j)
                    delta += table[j * 13 + 8] * k[j][i];
                errors[i] = delta * h;
                scale[i] = atol[i] + 1.e-8 * max(abs(y[i]), abs(next[i]));
            }
            const double error = norm(errors, scale);
            if (!std::isfinite(error)) return false;
            double growth = error == 0. ? 10. : std::clamp(.9 * std::pow(error, -.2), .2, 10.);
            if (error < 1.) {
                if (save_history) {
                    Segment step{t, h, y[Q]};
                    for (int j = 0; j < 7; ++j)
                        for (int i = 0; i < 4; ++i)
                            step.c[i] += table[13 * j + 9 + i] * k[j][Q];
                    history.pieces.push_back(step);
                }
                y.swap(next);
                t = end;
                k[0].swap(k[6]);
                if (rejected) growth = min(growth, 1.);
                rejected = false;
            } else {
                rejected = true;
            }
            h *= growth;
        }
        return true;
    }

    bool solve(double duration, const double *initial, double *result) const {
        auto &y = work.y;
        for (int attempt = 0; attempt < 3; ++attempt) {
            history.pieces.clear();
            std::fill(y.begin(), y.end(), 0.);
            std::copy_n(initial, ET, y.begin());
            if (!integrate(y, duration, attempt ? duration / 64 : duration,
                           attempt == 2 ? 1e-16 : 1e-14))
                return false;
            if (!std::all_of(y.begin(), y.end(), [](double v) { return std::isfinite(v); }))
                return false;
            if (*std::min_element(y.begin(), y.begin() + RUNOFF) >= -1e-12) break;
            if (attempt == 2) return false;
        }
        double deficit = 0.;
        for (int i = 0; i < RUNOFF; ++i) {
            if (y[i] < 0) {
                deficit -= y[i];
                y[i] = 0.;
            }
        }
        auto largest = std::max_element(y.begin(), y.begin() + RUNOFF);
        *largest = max(0., *largest - deficit);
        double incoming = 0.;
        for (auto *parent : parents)
            incoming += parent->exported;
        const double remaining = bypass ? 0. : volume + incoming + y[RUNOFF] - y[Q];
        history.exported = bypass ? incoming + y[RUNOFF] : y[Q];
        if (!std::isfinite(remaining) || !std::isfinite(history.exported) || remaining < -1.e-8 ||
            history.exported < 0)
            return false;
        // Returned row: depths, channel, export, ET and leakage volumes.
        std::copy_n(y.begin(), ET, result);
        double *volumes = result + ET;
        volumes[0] = max(0., remaining);
        volumes[1] = history.exported;
        volumes[2] = y[ET] * area;
        volumes[3] = y[LEAK] * area;
        return std::isfinite(volumes[2]) && std::isfinite(volumes[3]);
    }
};

// Mirrors balance._Budget. The caller passes a private copy for each
// transaction, so failed blocks cannot commit even the earlier intervals.
struct Budget {
    double scale, tolerance, incoming, outgoing, stored, leaked, residual, worst;
    size_t count, peak, failed;
    int strict;

    bool record(int n, int ns, int nf, double dt, const double *weights, const double *links,
                size_t stride, const double *inputs, const double *results, double exported) {
        double in = 0., out = exported, storage = 0., leakage = 0.;
        for (int i = 0; i < n; ++i) {
            const double area = links[stride * i];
            const double *f = inputs + size_t(ns + 1 + nf) * i + ns + 1;
            const double *row = results + size_t(ns + 4) * i;
            for (int j = 0; j < nf; ++j) {
                if (weights[j] == 0.) continue;
                if (f[j] < 0.) throw std::invalid_argument("negative exchange");
                if (weights[j] > 0.) in += area * dt * f[j];
                else out += area * dt * f[j];
            }
            double depth = 0.;
            for (int j = 0; j < ns; ++j) depth += row[j];
            storage += area * depth + row[ns];
            // Internal exports feed downstream links. Only the outlet leaves.
            out += row[ns + 2];
            leakage += row[ns + 3];
        }
        residual = (in - out - leakage) * scale - (storage * scale - stored);
        incoming += in * scale;
        outgoing += out * scale;
        leaked += leakage * scale;
        stored = storage * scale;
        ++count;
        if (count == 1 || abs(residual) > abs(worst)) {
            worst = residual;
            peak = count;
        }
        if (!std::isfinite(residual) || !std::isfinite(incoming) ||
            !std::isfinite(outgoing) || !std::isfinite(leaked)) return false;
        if (abs(residual) <= tolerance) return true;
        ++failed;
        return !strict;
    }
};

// The caller validates shapes. Each row contains:
// links: area, length, routing factor and power, bypass flag, parameters
// inputs: initial stores, channel volume, forcings
// results: final stores, channel, export, ET and leakage volumes
template <int Width>
int integrate_network(int n, int ns, int np, int nf, double duration, const int32_t *down,
                      const double *links, double *inputs, const double *table, double *results,
                      Rates rates, size_t steps, const double *series, double *exports,
                      size_t *completed, Budget *budget, const double *weights) noexcept {
    if (!rates || (budget && !weights) || n < 1 || ns < 1 || np < 0 || nf < 0) return -1;
    int i = 0;
    try {
        Work<Width> work(ns + 4);
        std::vector<History> streams(n);
        std::vector<std::vector<History *>> upstream(n);
        const size_t stride = 5 + np;
        // One interval for BMI, or a block of intervals for standalone runs.
        // The topology and RK scratch space are shared across hours, never
        // across simulations. Dense histories expire at each hour boundary.
        for (i = 0; i < n; ++i) {
            const int j = down[i];
            if (j != -1 && (j <= i || j >= n)) return -1;
            if (j != -1) upstream[j].push_back(&streams[i]);
        }
        for (size_t t = 0; t < steps; ++t) {
            for (i = 0; i < n; ++i) {
                const int j = down[i];
                const auto *g = links + stride * i;
                auto *row = inputs + size_t(ns + 1 + nf) * i;
                auto *out = results + size_t(ns + 4) * i;
                if (series) {
                    // Carry only the water stores and channel volume. ET, leakage,
                    // local runoff and export start at zero each interval.
                    if (t) std::copy_n(out, ns + 1, row);
                    std::copy_n(series + (t * n + i) * nf, nf, row + ns + 1);
                }
                streams[i].cursor = 0;
                // Bypassed reaches only consume interval totals.
                const bool save = j != -1 && links[stride * j + 4] == 0.;
                if (save && g[4] != 0.) return -1;
                Link<Width> link{ns, ns + 1, ns + 2, ns + 3,      work,  rates,     g + 5,
                                 row + ns + 1, g,      g[0],        g[2],  g[3],      row[ns],
                                 g[4] != 0.,   save,   upstream[i], table, streams[i]};
                if (!link.solve(duration, row, out)) return i + 1;
                // Intermediate rows in a block never return to NumPy.
                if (series) {
                    for (int v = 0; v < ns + 4; ++v)
                        if (!std::isfinite(out[v]) || out[v] < 0.) return i + 1;
                }
                for (auto *old : upstream[i])
                    std::vector<Segment>().swap(old->pieces);
            }
            if (budget && !budget->record(n, ns, nf, duration, weights, links, stride,
                                          inputs, results, streams.back().exported))
                return n + 1;
            if (exports) exports[t] = streams.back().exported;
            if (completed) *completed = t + 1;
        }
        return 0;
    } catch (const std::invalid_argument &) {
        return n + 2;
    } catch (const std::domain_error &) {
        return -2 - i;
    } catch (...) {
        return -1;
    }
}

extern "C" int advance_many_v3(int n, int ns, int np, int nf, double duration, const int32_t *down,
                            const double *links, double *inputs, const double *table,
                            double *results, Rates rates, size_t steps, const double *series,
                            double *exports, size_t *completed, Budget *budget, const double *weights) noexcept {
    // Four extra components accumulate ET, leakage, local runoff and export.
    const auto solve = ns == 3   ? integrate_network<7>
                       : ns == 5 ? integrate_network<9>
                                 : integrate_network<0>;
    return solve(n, ns, np, nf, duration, down, links, inputs, table, results, rates, steps, series,
                 exports, completed, budget, weights);
}

extern "C" int advance_v3(int n, int ns, int np, int nf, double duration, const int32_t *down,
                       const double *links, double *inputs, const double *table, double *results,
                       Rates rates, Budget *budget, const double *weights) noexcept {
    return advance_many_v3(n, ns, np, nf, duration, down, links, inputs, table, results, rates, 1,
                        nullptr, nullptr, nullptr, budget, weights);
}
} // namespace hlm
