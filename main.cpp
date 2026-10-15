#include <QApplication>
#include <QComboBox>
#include <QHBoxLayout>
#include <QImage>
#include <QKeySequence>
#include <QLabel>
#include <QMainWindow>
#include <QPainter>
#include <QPushButton>
#include <QShortcut>
#include <QSlider>
#include <QTimer>
#include <QVBoxLayout>
#include <QWidget>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <random>
#include <sstream>
#include <string_view>
#include <vector>

namespace {

constexpr double pi = 3.14159265358979323846;

struct Vec3 {
    double x = 0.0, y = 0.0, z = 0.0;
    Vec3 operator+(const Vec3& v) const { return {x + v.x, y + v.y, z + v.z}; }
    Vec3 operator-(const Vec3& v) const { return {x - v.x, y - v.y, z - v.z}; }
    Vec3 operator*(double s) const { return {x * s, y * s, z * s}; }
    Vec3 operator/(double s) const { return {x / s, y / s, z / s}; }
};

double dot(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
Vec3 cross(const Vec3& a, const Vec3& b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
double magnitude(const Vec3& v) { return std::sqrt(dot(v, v)); }
Vec3 normalized(const Vec3& v) {
    const double m = magnitude(v);
    return m > 1e-12 ? v / m : Vec3{1.0, 0.0, 0.0};
}
Vec3 rotate(const Vec3& v, const Vec3& axis, double angle) {
    const Vec3 n = normalized(axis);
    return v * std::cos(angle) + cross(n, v) * std::sin(angle)
        + n * (dot(n, v) * (1.0 - std::cos(angle)));
}
double clamp01(double v) { return std::clamp(v, 0.0, 1.0); }
double smooth(double low, double high, double value) {
    const double t = clamp01((value - low) / std::max(high - low, 1e-12));
    return t * t * (3.0 - 2.0 * t);
}

struct Plate { Vec3 seed, axis; double speed = 0.0, continentality = 0.0, area = 1.0, age = 0.0; };
struct Craton { int plate = 0; Vec3 center; double radius = 0.0, height = 0.0; };
struct Hotspot { Vec3 center; double strength = 0.0, radius = 0.0; };

class PlanetModel {
public:
    static constexpr std::array<std::array<int, 2>, 4> resolutions{{
        {{256, 128}}, {{384, 192}}, {{512, 256}}, {{768, 384}}
    }};

    int width = 384, height = 192, plateCount = 16, initialPlateCount = 16, steps = 0;
    std::uint32_t seed = 42;
    double time = 0.0, seaLevel = 0.0, azimuth = -48.0;
    double landFraction = 0.0, meanElevation = 0.0, meanOceanAge = 0.0;
    QString lastEvent = "Pangeia inicial";
    std::vector<Plate> plates;
    std::vector<Craton> cratons;
    std::vector<Hotspot> hotspots;
    QImage map;
    QImage baseMap;

    void reset(std::uint32_t newSeed, int count, int resolution, double seaOffset) {
        seed = newSeed;
        plateCount = std::clamp(count, 8, 32);
        initialPlateCount = plateCount;
        const auto size = resolutions.at(static_cast<std::size_t>(std::clamp(resolution, 0, 3)));
        width = size[0]; height = size[1]; seaLevel = seaOffset; steps = 0; time = 0.0;
        std::mt19937_64 rng(seed);
        dynamicsRng.seed(static_cast<std::uint64_t>(seed) ^ 0x9E3779B97F4A7C15ULL);
        std::uniform_real_distribution<double> signedUnit(-1.0, 1.0), angle(0.0, 2.0 * pi);
        std::gamma_distribution<double> areaDistribution(1.0, 1.0), continental(1.45, 1.0), oceanic(1.85, 1.0);
        plates.clear(); cratons.clear(); hotspots.clear();
        const Vec3 pangea = randomUnit(rng, signedUnit, angle);
        std::vector<double> areas(static_cast<std::size_t>(plateCount));
        for (double& area : areas) area = std::pow(areaDistribution(rng) + 0.15, 0.8);
        const double average = std::accumulate(areas.begin(), areas.end(), 0.0) / plateCount;

        for (int index = 0; index < plateCount; ++index) {
            Vec3 location = randomUnit(rng, signedUnit, angle);
            double bestSpread = 2.0;
            for (int attempt = 0; attempt < 24; ++attempt) {
                const Vec3 candidate = randomUnit(rng, signedUnit, angle);
                double nearest = -1.0;
                for (const Plate& plate : plates) nearest = std::max(nearest, dot(candidate, plate.seed));
                if (plates.empty() || nearest < bestSpread) { location = candidate; bestSpread = nearest; }
            }
            const Vec3 away = normalized(location - pangea * dot(location, pangea));
            const Vec3 axis = normalized(cross(location, away) * 0.65 + randomUnit(rng, signedUnit, angle) * 0.35);
            const double area = std::max(0.15, areas[static_cast<std::size_t>(index)] / std::max(average, 1e-9));
            const double continentalValue = continental(rng), oceanicValue = oceanic(rng);
            Plate plate{normalized(location), axis,
                std::uniform_real_distribution<double>(0.0015, 0.0095)(rng) / std::max(1.0, std::sqrt(area)),
                std::clamp(continentalValue / std::max(continentalValue + oceanicValue, 1e-9), 0.05, 0.95),
                area, std::uniform_real_distribution<double>(5.0, 180.0)(rng)};
            plates.push_back(plate);
            const int cratonCount = std::uniform_int_distribution<int>(1, 3)(rng);
            for (int j = 0; j < cratonCount; ++j) {
                cratons.push_back({index,
                    normalized(rotate(plate.seed, randomUnit(rng, signedUnit, angle),
                                      std::uniform_real_distribution<double>(0.0, 0.75)(rng))),
                    std::uniform_real_distribution<double>(0.07, 0.19)(rng),
                    std::uniform_real_distribution<double>(0.2, 0.75)(rng)});
            }
        }
        for (int i = 0; i < std::max(3, plateCount / 2); ++i) {
            hotspots.push_back({randomUnit(rng, signedUnit, angle),
                std::uniform_real_distribution<double>(0.3, 1.0)(rng),
                std::uniform_real_distribution<double>(0.025, 0.09)(rng)});
        }
        recompute();
    }

    void setSeaLevel(double value) { seaLevel = value; recompute(); }

    void step(int count) {
        for (int i = 0; i < count; ++i) {
            for (Plate& plate : plates) {
                plate.seed = normalized(rotate(plate.seed, plate.axis, plate.speed * 0.75));
                plate.age = std::min(240.0, plate.age + 0.26);
            }
            for (Craton& craton : cratons) {
                if (craton.plate < static_cast<int>(plates.size())) {
                    const Plate& plate = plates[static_cast<std::size_t>(craton.plate)];
                    craton.center = normalized(rotate(craton.center, plate.axis, plate.speed * 0.75));
                }
            }
            for (Hotspot& hotspot : hotspots) hotspot.strength *= 0.9994;
            ++steps; time += 0.75;
            if (steps % 18 == 0) reorganizePlates();
        }
        azimuth = std::fmod(azimuth + 0.65 * count, 360.0);
        recompute();
    }

    void changeDirections() {
        std::mt19937_64 rng(static_cast<std::uint64_t>(seed) + static_cast<std::uint64_t>(steps) + 17U);
        std::uniform_real_distribution<double> signedUnit(-1.0, 1.0), angle(0.0, 2.0 * pi);
        for (Plate& plate : plates) plate.axis = normalized(plate.axis * 0.4 + randomUnit(rng, signedUnit, angle) * 0.6);
        recompute();
    }

    QImage elevationImage() const {
        QImage result(width, height, QImage::Format_RGB32);
        for (int y = 0; y < height; ++y) {
            auto* row = reinterpret_cast<QRgb*>(result.scanLine(y));
            for (int x = 0; x < width; ++x) {
                const int shade = static_cast<int>(clamp01((elevations[static_cast<std::size_t>(y * width + x)] + 0.6) / 2.0) * 255.0);
                row[x] = qRgb(shade, shade, shade);
            }
        }
        return result;
    }

    QImage plateImage(bool boundaries = true) const {
        QImage result(width, height, QImage::Format_RGB32);
        for (int y = 0; y < height; ++y) {
            auto* row = reinterpret_cast<QRgb*>(result.scanLine(y));
            for (int x = 0; x < width; ++x) {
                const int type = boundaries ? boundaryAt(x, y) : 0;
                row[x] = type == 1 ? qRgb(224, 52, 43) :
                    (type == 2 ? qRgb(242, 174, 39) :
                    (type == 3 ? qRgb(24, 166, 133) : palette(plateAt(x, y))));
            }
        }
        return result;
    }

    QImage naturalImage(bool boundaries) const { return boundaries ? map : baseMap; }

    int plateAt(int x, int y) const { return plateIds[static_cast<std::size_t>(y * width + x)]; }
    int boundaryAt(int x, int y) const { return boundaryTypes[static_cast<std::size_t>(y * width + x)]; }
    double elevationAt(int x, int y) const { return elevations[static_cast<std::size_t>(y * width + x)]; }

    QString summary() const {
        std::ostringstream text;
        text << "Seed: " << seed << "\nTempo geologico: " << std::fixed << std::setprecision(1) << time << " Ma\n"
             << "Passos: " << steps << "\nResolucao: " << width << " x " << height << "\n"
             << "Placas: " << plates.size() << "\nTerra emersa: " << std::setprecision(1) << landFraction * 100.0 << "%\n"
             << "Elevacao media: " << std::setprecision(3) << meanElevation << "\n"
             << "Idade oceanica media: " << std::setprecision(0) << meanOceanAge << " Ma\n"
             << "Hotspots ativos: " << hotspots.size() << "\nEvento: " << lastEvent.toStdString()
             << "\nFronteiras: vermelho convergente, amarelo transformante, verde divergente";
        return QString::fromStdString(text.str());
    }

private:
    std::vector<int> plateIds, boundaryTypes;
    std::vector<double> elevations;
    bool showTint = false;
    std::mt19937_64 dynamicsRng{42};

    static Vec3 randomUnit(std::mt19937_64& rng, std::uniform_real_distribution<double>& zDistribution,
                          std::uniform_real_distribution<double>& angleDistribution) {
        const double z = zDistribution(rng), theta = angleDistribution(rng);
        const double radius = std::sqrt(std::max(0.0, 1.0 - z * z));
        return {radius * std::cos(theta), radius * std::sin(theta), z};
    }

    void reorganizePlates() {
        const int minimum = std::max(8, static_cast<int>(std::round(initialPlateCount * 0.65)));
        const int maximum = std::max(initialPlateCount + 5, static_cast<int>(std::round(initialPlateCount * 1.35)));
        const double roll = std::uniform_real_distribution<double>(0.0, 1.0)(dynamicsRng);
        const bool canSplit = static_cast<int>(plates.size()) < maximum;
        const bool canMerge = static_cast<int>(plates.size()) > minimum;

        if (roll < 0.13 && canSplit) {
            std::vector<double> weights;
            weights.reserve(plates.size());
            for (const Plate& plate : plates) weights.push_back(std::max(plate.area, 0.1));
            const std::size_t parentIndex = std::discrete_distribution<std::size_t>(weights.begin(), weights.end())(dynamicsRng);
            Plate& parent = plates[parentIndex];
            Plate child = parent;
            const double share = std::uniform_real_distribution<double>(0.22, 0.38)(dynamicsRng);
            const double angle = std::uniform_real_distribution<double>(0.10, 0.24)(dynamicsRng);
            std::uniform_real_distribution<double> signedUnit(-1.0, 1.0), angleDistribution(0.0, 2.0 * pi);
            const Vec3 randomDirection = randomUnit(dynamicsRng, signedUnit, angleDistribution);
            const Vec3 tangent = normalized(randomDirection - parent.seed * dot(parent.seed, randomDirection));
            parent.area = std::max(0.25, parent.area * (1.0 - share * 0.55));
            child.seed = normalized(parent.seed * std::cos(angle) + tangent * std::sin(angle));
            child.axis = normalized(parent.axis * 0.78 + randomUnit(dynamicsRng, signedUnit, angleDistribution) * 0.22);
            child.speed = std::clamp(parent.speed * std::uniform_real_distribution<double>(0.78, 1.24)(dynamicsRng), 0.0012, 0.0105);
            child.continentality = std::clamp(parent.continentality
                + std::uniform_real_distribution<double>(-0.12, 0.12)(dynamicsRng), 0.04, 0.96);
            child.area = std::max(0.16, parent.area * share);
            child.age = std::max(2.0, parent.age * std::uniform_real_distribution<double>(0.18, 0.55)(dynamicsRng));
            plates.push_back(child);
            if (std::uniform_real_distribution<double>(0.0, 1.0)(dynamicsRng) < 0.65) {
                cratons.push_back({static_cast<int>(plates.size()) - 1, child.seed,
                    std::uniform_real_distribution<double>(0.08, 0.20)(dynamicsRng),
                    std::uniform_real_distribution<double>(0.18, 0.58)(dynamicsRng)});
            }
            lastEvent = QString("cisao de placa %1").arg(parentIndex);
        } else if (roll < 0.22 && canMerge && plates.size() > 1) {
            std::size_t left = 0, right = 1;
            double closest = -2.0;
            for (std::size_t i = 0; i < plates.size(); ++i) {
                for (std::size_t j = i + 1; j < plates.size(); ++j) {
                    const double similarity = dot(plates[i].seed, plates[j].seed);
                    if (similarity > closest) { closest = similarity; left = i; right = j; }
                }
            }
            const std::size_t survivorIndex = plates[left].area >= plates[right].area ? left : right;
            const std::size_t removedIndex = survivorIndex == left ? right : left;
            Plate& survivor = plates[survivorIndex];
            const Plate removed = plates[removedIndex];
            survivor.seed = normalized(survivor.seed * survivor.area + removed.seed * removed.area * 0.55);
            survivor.axis = normalized(survivor.axis * 0.75 + removed.axis * 0.25);
            survivor.speed = (survivor.speed * 0.82 + removed.speed * 0.18) * 0.96;
            survivor.area += removed.area * 0.55;
            survivor.age = std::max(survivor.age, removed.age);
            survivor.continentality = std::clamp(survivor.continentality * 0.8 + removed.continentality * 0.2, 0.04, 0.96);
            const int newSurvivor = static_cast<int>(survivorIndex > removedIndex ? survivorIndex - 1 : survivorIndex);
            for (Craton& craton : cratons) {
                if (craton.plate == static_cast<int>(removedIndex)) craton.plate = newSurvivor;
                else if (craton.plate > static_cast<int>(removedIndex)) --craton.plate;
            }
            plates.erase(plates.begin() + static_cast<std::ptrdiff_t>(removedIndex));
            lastEvent = QString("fusao de placas %1/%2").arg(left).arg(right);
        }
    }

    QRgb palette(int id) const {
        static constexpr std::array<std::array<int, 3>, 12> colors{{
            {{47,112,116}}, {{97,139,111}}, {{166,155,105}}, {{75,122,158}},
            {{157,116,91}}, {{84,145,133}}, {{113,119,162}}, {{164,139,87}},
            {{75,133,148}}, {{151,111,126}}, {{116,146,87}}, {{100,128,151}}
        }};
        const auto& c = colors[static_cast<std::size_t>(id) % colors.size()];
        return qRgb(c[0], c[1], c[2]);
    }

    double noise(double x, double y, double scale) const {
        const double sx = x * scale, sy = y * scale;
        const int x0 = static_cast<int>(std::floor(sx)), y0 = static_cast<int>(std::floor(sy));
        const double tx = smooth(0.0, 1.0, sx - x0), ty = smooth(0.0, 1.0, sy - y0);
        auto hash = [this](int ix, int iy) {
            std::uint64_t v = static_cast<std::uint64_t>(seed)
                ^ (static_cast<std::uint64_t>(static_cast<std::uint32_t>(ix)) * 0x9E3779B185EBCA87ULL)
                ^ (static_cast<std::uint64_t>(static_cast<std::uint32_t>(iy)) * 0xC2B2AE3D27D4EB4FULL);
            v ^= v >> 30; v *= 0xBF58476D1CE4E5B9ULL; v ^= v >> 27;
            v *= 0x94D049BB133111EBULL; v ^= v >> 31;
            return static_cast<double>(v & 0xFFFFFFU) / 8388607.5 - 1.0;
        };
        const double top = hash(x0, y0) * (1.0 - tx) + hash(x0 + 1, y0) * tx;
        const double bottom = hash(x0, y0 + 1) * (1.0 - tx) + hash(x0 + 1, y0 + 1) * tx;
        return top * (1.0 - ty) + bottom * ty;
    }

    Vec3 pointAt(int x, int y) const {
        const double longitude = (static_cast<double>(x) / width * 2.0 - 1.0) * pi;
        const double latitude = (0.5 - static_cast<double>(y) / height) * pi;
        return {std::cos(latitude) * std::cos(longitude), std::cos(latitude) * std::sin(longitude), std::sin(latitude)};
    }

    void recompute() {
        const std::size_t pixelCount = static_cast<std::size_t>(width * height);
        plateIds.resize(pixelCount); boundaryTypes.assign(pixelCount, 0); elevations.resize(pixelCount);
        map = QImage(width, height, QImage::Format_RGB32);
        baseMap = QImage(width, height, QImage::Format_RGB32);
        double land = 0.0, elevationSum = 0.0, oceanAge = 0.0;
        for (int y = 0; y < height; ++y) {
            auto* row = reinterpret_cast<QRgb*>(map.scanLine(y));
            auto* baseRow = reinterpret_cast<QRgb*>(baseMap.scanLine(y));
            const double latitude = std::abs((0.5 - static_cast<double>(y) / height) * pi);
            for (int x = 0; x < width; ++x) {
                const std::size_t offset = static_cast<std::size_t>(y * width + x);
                const Vec3 point = pointAt(x, y);
                int first = 0, second = 0;
                double best = -2.0, next = -2.0;
                for (int i = 0; i < static_cast<int>(plates.size()); ++i) {
                    const Plate& candidate = plates[static_cast<std::size_t>(i)];
                    const double score = dot(point, candidate.seed) + std::log(std::max(candidate.area, 0.1)) * 0.018;
                    if (score > best) { next = best; second = first; best = score; first = i; }
                    else if (score > next) { next = score; second = i; }
                }
                plateIds[offset] = first;
                const double boundary = best - next;
                int type = 0;
                if (boundary < 0.018) {
                    const Plate& a = plates[static_cast<std::size_t>(first)];
                    const Plate& b = plates[static_cast<std::size_t>(second)];
                    const Vec3 relative = cross(b.axis, point) * b.speed - cross(a.axis, point) * a.speed;
                    const Vec3 normal = normalized(b.seed - a.seed * dot(a.seed, b.seed));
                    const double normalSpeed = dot(relative, normal);
                    const double tangentSpeed = magnitude(relative - normal * normalSpeed);
                    type = tangentSpeed > std::abs(normalSpeed) * 1.25 ? 2 : (normalSpeed < 0.0 ? 1 : 3);
                }
                boundaryTypes[offset] = type;
                const Plate& plate = plates[static_cast<std::size_t>(first)];
                const double lon = static_cast<double>(x) / width, lat = static_cast<double>(y) / height;
                const double boundaryLift = std::exp(-boundary * 95.0);
                double h = (plate.continentality - 0.48) * 0.8 + noise(lon, lat, 6.0) * 0.105 + noise(lon, lat, 19.0) * 0.045;
                if (type == 1) h += 0.45 * boundaryLift;
                if (type == 3) h -= 0.28 * boundaryLift;
                for (const Craton& craton : cratons) {
                    if (craton.plate != first) continue;
                    const double d = std::acos(std::clamp(dot(point, craton.center), -1.0, 1.0));
                    h += craton.height * std::exp(-std::pow(d / std::max(craton.radius, 1e-4), 2.0));
                }
                double hotspotField = 0.0;
                for (const Hotspot& hotspot : hotspots) {
                    const double d = std::acos(std::clamp(dot(point, hotspot.center), -1.0, 1.0));
                    hotspotField += hotspot.strength * std::exp(-std::pow(d / hotspot.radius, 2.0));
                }
                h += hotspotField * 0.55 - seaLevel;
                elevations[offset] = h; elevationSum += h;
                if (h > 0.0) land += 1.0; else oceanAge += plate.age;
                const double moisture = clamp01(0.58 + noise(lon, lat, 10.0) * 0.25 + std::cos(latitude) * 0.18);
                const double temperature = clamp01(1.0 - latitude / (pi * 0.60) - std::max(0.0, h) * 0.18);
                const double rainfall = clamp01(moisture * temperature * 1.35);
                const double river = smooth(0.77, 0.99, rainfall + noise(lon, lat, 42.0) * 0.20)
                    * smooth(-0.02, 0.12, h);
                std::array<double, 3> color{};
                if (h < -0.07) {
                    const double depth = clamp01((-h - 0.07) * 1.7);
                    color = {0.035 + depth * 0.025, 0.18 + depth * 0.17, 0.29 + depth * 0.22};
                } else {
                    const double dry = 1.0 - moisture;
                    color = {0.18 + dry * 0.48, 0.36 + moisture * 0.26, 0.16 + moisture * 0.22};
                    const std::array<double, 3> riverColor{0.09, 0.34, 0.48};
                    for (std::size_t channel = 0; channel < color.size(); ++channel) {
                        color[channel] = color[channel] * (1.0 - river * 0.65) + riverColor[channel] * river * 0.65;
                    }
                    if (h > 0.28) color = {0.39, 0.38, 0.33};
                    if (h > 0.48) color = {0.77, 0.78, 0.74};
                }
                const double ice = smooth(0.66, 0.88, latitude + (1.0 - temperature) * 0.24);
                for (double& channel : color) channel = channel * (1.0 - ice * 0.82) + ice * 0.88;
                color[0] = color[0] * (1.0 - hotspotField * 0.20) + hotspotField * 0.8;
                if (showTint) {
                    const QRgb tint = palette(first);
                    color[0] = color[0] * 0.64 + qRed(tint) / 255.0 * 0.36;
                    color[1] = color[1] * 0.64 + qGreen(tint) / 255.0 * 0.36;
                    color[2] = color[2] * 0.64 + qBlue(tint) / 255.0 * 0.36;
                }
                const QRgb natural = qRgb(static_cast<int>(clamp01(color[0]) * 255.0),
                                          static_cast<int>(clamp01(color[1]) * 255.0),
                                          static_cast<int>(clamp01(color[2]) * 255.0));
                baseRow[x] = natural;
                row[x] = type == 1 && boundaryLift > 0.35 ? qRgb(212, 41, 33) :
                    (type == 2 && boundaryLift > 0.35 ? qRgb(242, 174, 39) :
                    (type == 3 && boundaryLift > 0.45 && h < -0.07 ? qRgb(20, 143, 125) : natural));
            }
        }
        const double total = static_cast<double>(pixelCount);
        landFraction = land / total; meanElevation = elevationSum / total;
        meanOceanAge = oceanAge / std::max(1.0, total - land);
    }

public:
    void setTint(bool enabled) { showTint = enabled; recompute(); }
};

class PlanetCanvas final : public QWidget {
public:
    explicit PlanetCanvas(QWidget* parent = nullptr) : QWidget(parent) { setMinimumSize(900, 520); }
    PlanetModel* model = nullptr;
    bool running = true, showVectors = false, showBoundaries = true, elevationMode = false, platesMode = false;

protected:
    void paintEvent(QPaintEvent*) override {
        QPainter painter(this); painter.setRenderHint(QPainter::Antialiasing);
        painter.fillRect(rect(), QColor("#10191b"));
        if (model == nullptr || model->map.isNull()) return;
        const int margin = 18, infoWidth = std::clamp(width() / 5, 190, 300);
        const int globeSize = std::min(height() - 2 * margin, width() / 3);
        const QRect mapRect(margin, margin, width() - infoWidth - globeSize - 4 * margin, height() - 2 * margin);
        const QRect globeRect(width() - infoWidth - globeSize - 2 * margin, (height() - globeSize) / 2, globeSize, globeSize);
        const QRect infoRect(width() - infoWidth - margin, margin, infoWidth, height() - 2 * margin);
        const QImage image = elevationMode ? model->elevationImage() :
            (platesMode ? model->plateImage(showBoundaries) : model->naturalImage(showBoundaries));
        painter.drawImage(mapRect, image); painter.setPen(QPen(QColor("#d6e1dd"), 1)); painter.drawRect(mapRect);
        painter.setPen(QColor("#e8efec"));
        painter.drawText(mapRect.adjusted(0, 5, 0, 0), Qt::AlignHCenter | Qt::AlignTop, "MAPA EQUIRETANGULAR 2:1");
        if (showVectors && !elevationMode && !platesMode) drawVectors(painter, mapRect);
        drawGlobe(painter, globeRect, image);
        painter.setPen(QPen(QColor("#344448"), 1)); painter.drawRoundedRect(infoRect, 5, 5);
        painter.setPen(QColor("#e5eeea"));
        painter.drawText(infoRect.adjusted(12, 12, -12, -12), Qt::AlignLeft | Qt::AlignTop,
                         QString(running ? "RODANDO\n\n" : "PAUSADO\n\n") + model->summary());
    }

private:
    void drawVectors(QPainter& painter, const QRect& rect) {
        painter.save(); painter.setPen(QPen(QColor("#101719"), 1.4));
        for (const Plate& plate : model->plates) {
            const double lon = std::atan2(plate.seed.y, plate.seed.x) + model->azimuth * pi / 180.0;
            const double lat = std::asin(std::clamp(plate.seed.z, -1.0, 1.0));
            const Vec3 future = normalized(rotate(plate.seed, plate.axis, plate.speed * 85.0));
            double delta = std::atan2(future.y, future.x) + model->azimuth * pi / 180.0 - lon;
            const double futureLat = std::asin(std::clamp(future.z, -1.0, 1.0));
            while (delta > pi) delta -= 2.0 * pi;
            while (delta < -pi) delta += 2.0 * pi;
            const QPointF start(rect.left() + (lon / (2.0 * pi) + 0.5) * rect.width(), rect.top() + (0.5 - lat / pi) * rect.height());
            const QPointF end(start.x() + delta / (2.0 * pi) * rect.width(), rect.top() + (0.5 - futureLat / pi) * rect.height());
            if (std::abs(delta) < 1.7) painter.drawLine(start, end);
            painter.drawEllipse(start, 2.5, 2.5);
        }
        painter.restore();
    }

    void drawGlobe(QPainter& painter, const QRect& rect, const QImage& image) {
        painter.save(); painter.setPen(Qt::NoPen); painter.setBrush(QColor("#081015")); painter.drawEllipse(rect);
        const double radius = rect.width() * 0.48, rotation = model->azimuth * pi / 180.0;
        const QPointF center = rect.center();
        const int stride = std::max(1, model->width / 120);
        for (int y = 0; y < model->height; y += stride) for (int x = 0; x < model->width; x += stride) {
            const double lon = (static_cast<double>(x) / model->width * 2.0 - 1.0) * pi + rotation;
            const double lat = (0.5 - static_cast<double>(y) / model->height) * pi;
            const double front = std::cos(lat) * std::cos(lon);
            if (front <= 0.0) continue;
            const double r = radius * (1.0 + std::clamp(model->elevationAt(x, y), -1.0, 1.5) * 0.025);
            const QPointF point(center.x() + r * std::cos(lat) * std::sin(lon), center.y() - r * std::sin(lat));
            QColor color = image.pixelColor(x, y);
            const double light = 0.38 + 0.62 * clamp01(0.25 + front * 0.72 - std::cos(lat) * std::sin(lon) * 0.18);
            color.setRed(static_cast<int>(color.red() * light)); color.setGreen(static_cast<int>(color.green() * light));
            color.setBlue(static_cast<int>(color.blue() * light)); painter.setBrush(color);
            const double pointSize = std::max(1.0, radius * 2.0 * stride / model->width);
            painter.drawEllipse(point, pointSize, pointSize);
        }
        painter.setPen(QColor("#d6e1dd")); painter.drawText(rect.adjusted(0, 4, 0, 0), Qt::AlignHCenter | Qt::AlignTop, "GLOBO 3D");
        painter.restore();
    }
};

class MainWindow final : public QMainWindow {
public:
    MainWindow() {
        setWindowTitle("Simulador planetario de placas tectonicas - C++"); resize(1500, 900);
        buildUi(); resetModel(seed, plateSlider->value(), resolutionBox->currentIndex(), seaSlider->value() / 100.0);
        timer = new QTimer(this); timer->setInterval(120);
        connect(timer, &QTimer::timeout, this, [this] { tick(); }); timer->start();
    }

private:
    PlanetModel model;
    PlanetCanvas* canvas = nullptr;
    QTimer* timer = nullptr;
    QSlider *speedSlider = nullptr, *plateSlider = nullptr, *seaSlider = nullptr;
    QComboBox* resolutionBox = nullptr;
    QLabel* status = nullptr;
    QPushButton* pauseButton = nullptr;
    bool running = true, showVectors = false, showBoundaries = true, showTint = false, elevationMode = false, platesMode = false;
    std::uint32_t seed = std::random_device{}();

    void buildUi() {
        auto* central = new QWidget(this); auto* layout = new QVBoxLayout(central);
        layout->setContentsMargins(10, 10, 10, 6); canvas = new PlanetCanvas(central); layout->addWidget(canvas, 1);
        auto* controls = new QHBoxLayout();
        auto addButton = [this, controls](const QString& title, auto action) {
            auto* button = new QPushButton(title, this); controls->addWidget(button);
            connect(button, &QPushButton::clicked, this, action); return button;
        };
        pauseButton = addButton("Pausar", [this] { running = !running; pauseButton->setText(running ? "Pausar" : "Continuar"); canvas->running = running; updateCanvas(); });
        addButton("Novo planeta", [this] { seed = std::random_device{}(); resetModel(seed, plateSlider->value(), resolutionBox->currentIndex(), seaSlider->value() / 100.0); });
        addButton("Reiniciar", [this] { resetModel(seed, plateSlider->value(), resolutionBox->currentIndex(), seaSlider->value() / 100.0); });
        addButton("Salvar mapa", [this] { saveImage(model.map, "mapa_tectonico"); });
        addButton("Salvar elevacao", [this] { saveImage(model.elevationImage(), "elevacao"); });
        addButton("Salvar placas", [this] { saveImage(model.plateImage(), "placas"); });
        addButton("Fronteiras", [this] { showBoundaries = !showBoundaries; canvas->showBoundaries = showBoundaries; updateCanvas(); });
        addButton("Vetores", [this] { showVectors = !showVectors; canvas->showVectors = showVectors; updateCanvas(); });
        addButton("Tintas", [this] { showTint = !showTint; model.setTint(showTint); updateCanvas(); });
        addButton("Direcoes", [this] { model.changeDirections(); updateCanvas(); });
        layout->addLayout(controls);

        auto* settings = new QHBoxLayout(); speedSlider = makeSlider(1, 20, 2); plateSlider = makeSlider(12, 24, 16); seaSlider = makeSlider(-18, 50, 0);
        resolutionBox = new QComboBox(this); resolutionBox->addItems({"Rapida 256x128", "Padrao 384x192", "Alta 512x256", "Ultra 768x384"}); resolutionBox->setCurrentIndex(1);
        settings->addWidget(new QLabel("Passos/frame", this)); settings->addWidget(speedSlider, 1);
        settings->addWidget(new QLabel("Placas", this)); settings->addWidget(plateSlider, 1);
        settings->addWidget(new QLabel("Nivel do mar", this)); settings->addWidget(seaSlider, 1);
        settings->addWidget(new QLabel("Resolucao", this)); settings->addWidget(resolutionBox); layout->addLayout(settings);

        auto* modes = new QHBoxLayout();
        auto* natural = new QPushButton("Mapa natural", this); auto* elevation = new QPushButton("Elevacao", this);
        auto* plates = new QPushButton("Somente placas", this);
        modes->addWidget(natural); modes->addWidget(elevation); modes->addWidget(plates); modes->addStretch(1);
        status = new QLabel("Pronto", this); modes->addWidget(status); layout->addLayout(modes); setCentralWidget(central);
        connect(natural, &QPushButton::clicked, this, [this] { elevationMode = false; platesMode = false; updateCanvas(); });
        connect(elevation, &QPushButton::clicked, this, [this] { elevationMode = true; platesMode = false; updateCanvas(); });
        connect(plates, &QPushButton::clicked, this, [this] { elevationMode = false; platesMode = true; updateCanvas(); });
        connect(plateSlider, &QSlider::valueChanged, this, [this](int value) { resetModel(seed, value, resolutionBox->currentIndex(), seaSlider->value() / 100.0); });
        connect(seaSlider, &QSlider::valueChanged, this, [this](int value) { model.setSeaLevel(value / 100.0); updateCanvas(); });
        connect(resolutionBox, qOverload<int>(&QComboBox::currentIndexChanged), this,
                [this](int index) { resetModel(seed, plateSlider->value(), index, seaSlider->value() / 100.0); });
        auto addShortcut = [this](int key, auto action) {
            auto* shortcut = new QShortcut(QKeySequence(key), this);
            connect(shortcut, &QShortcut::activated, this, action);
        };
        addShortcut(Qt::Key_Space, [this] { pauseButton->click(); });
        addShortcut(Qt::Key_N, [this] { seed = std::random_device{}(); resetModel(seed, plateSlider->value(), resolutionBox->currentIndex(), seaSlider->value() / 100.0); });
        addShortcut(Qt::Key_R, [this] { resetModel(seed, plateSlider->value(), resolutionBox->currentIndex(), seaSlider->value() / 100.0); });
        addShortcut(Qt::Key_M, [this] { saveImage(model.map, "mapa_tectonico"); });
        addShortcut(Qt::Key_B, [this] { showBoundaries = !showBoundaries; canvas->showBoundaries = showBoundaries; updateCanvas(); });
        addShortcut(Qt::Key_V, [this] { showVectors = !showVectors; canvas->showVectors = showVectors; updateCanvas(); });
        addShortcut(Qt::Key_D, [this] { model.changeDirections(); updateCanvas(); });
        addShortcut(Qt::Key_G, [this] { elevationMode = !elevationMode; platesMode = false; updateCanvas(); });
        addShortcut(Qt::Key_P, [this] { platesMode = !platesMode; elevationMode = false; updateCanvas(); });
        addShortcut(Qt::Key_E, [this] { saveImage(model.elevationImage(), "elevacao"); });
        addShortcut(Qt::Key_T, [this] { saveImage(model.plateImage(), "placas"); });
        setStyleSheet("QMainWindow { background: #10191b; color: #e8efec; } QWidget { color: #e8efec; } QPushButton, QComboBox { background: #263638; border: 1px solid #496064; padding: 6px 9px; } QPushButton:hover { background: #355052; } QSlider::groove:horizontal { height: 5px; background: #34494b; } QSlider::handle:horizontal { background: #58b5a5; width: 13px; margin: -5px 0; border-radius: 6px; }");
    }

    QSlider* makeSlider(int minimum, int maximum, int value) {
        auto* slider = new QSlider(Qt::Horizontal, this); slider->setRange(minimum, maximum); slider->setValue(value); return slider;
    }
    void resetModel(std::uint32_t newSeed, int count, int resolution, double sea) {
        model.reset(newSeed, count, resolution, sea); model.setTint(showTint);
        canvas->model = &model; canvas->running = running; canvas->showVectors = showVectors;
        canvas->showBoundaries = showBoundaries; canvas->elevationMode = elevationMode; canvas->platesMode = platesMode;
        status->setText(QString("Planeta %1 gerado | %2 Ma").arg(newSeed).arg(model.time, 0, 'f', 1)); updateCanvas();
    }
    void tick() {
        if (!running) return;
        model.step(speedSlider->value());
        status->setText(QString("%1 Ma | passo %2 | seed %3").arg(model.time, 0, 'f', 1).arg(model.steps).arg(model.seed)); updateCanvas();
    }
    void updateCanvas() { canvas->update(); }
    void saveImage(const QImage& image, const QString& prefix) {
        const QString filename = QString("%1_seed%2_%3Ma.png").arg(prefix).arg(model.seed)
            .arg(static_cast<int>(std::round(model.time)), 5, 10, QLatin1Char('0'));
        if (image.save(filename, "PNG")) status->setText("Salvo: " + filename);
        else status->setText("Falha ao salvar: " + filename);
    }
};

} // namespace

int main(int argc, char* argv[]) {
    if (argc > 1 && std::string_view(argv[1]) == "--self-test") {
        PlanetModel first;
        PlanetModel second;
        first.reset(42, 12, 0, 0.0);
        second.reset(42, 12, 0, 0.0);
        if (first.map != second.map || first.plates.size() != 12 || first.width != 256 || first.height != 128) {
            std::cerr << "Self-test failed: generation is not reproducible.\n";
            return 1;
        }
        first.step(540);
        second.step(540);
        if (first.steps != 540 || std::abs(first.time - 405.0) > 1e-9) {
            std::cerr << "Self-test failed: time stepping is inconsistent.\n";
            return 1;
        }
        const int maximumPlates = std::max(17, static_cast<int>(std::round(12 * 1.35)));
        if (first.map != second.map || first.plates.size() < 8
            || first.plates.size() > static_cast<std::size_t>(maximumPlates)
            || !std::isfinite(first.landFraction) || !std::isfinite(first.meanElevation)
            || !std::isfinite(first.meanOceanAge)) {
            std::cerr << "Self-test failed: evolved model is invalid or not reproducible.\n";
            return 1;
        }
        const QImage seaLevelMap = first.map;
        first.setSeaLevel(0.35);
        if (first.map == seaLevelMap) {
            std::cerr << "Self-test failed: sea level does not affect the generated map.\n";
            return 1;
        }
        std::cout << "Self-test passed: deterministic generation/evolution, plate reorganization, and sea-level response.\n";
        return 0;
    }
    QApplication app(argc, argv);
    MainWindow window;
    window.show();
    return app.exec();
}