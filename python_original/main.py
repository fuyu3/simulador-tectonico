#!/usr/bin/env python3
"""
Simulador planetario de placas tectonicas.

Execute com:
    python main.py
    python main.py --vulkan
    python main.py --cpu   # fallback sem GPU

O programa gera um planeta em projecao equiretangular 2:1, divide toda a
superficie em placas aleatorias, cria massas de terra, montanhas, dorsais,
fossas e abre a mesma textura em uma esfera 3D numa janela separada.

Atalhos:
    Espaco  pausa/continua
    N       novo planeta
    R       reinicia a semente atual
    M       salva o mapa 2:1 como PNG
    B       liga/desliga fronteiras tectonicas
    V       liga/desliga vetores das placas
    G       alterna mapa natural/elevacao grayscale
    P       mostra somente placas tectonicas
    E       salva somente elevacao
    T       salva somente placas tectonicas
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import matplotlib
# Configure matplotlib backend before creating figures
# Try interactive backends first, fall back gracefully
_backends_to_try = ['Qt5Agg', 'GTK3Agg', 'TkAgg', 'WxAgg', 'Agg']
_backend_set = False
for backend in _backends_to_try:
    try:
        matplotlib.use(backend, force=True)
        _backend_set = True
        break
    except Exception:
        continue

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from matplotlib.widgets import Button, Slider

# Importa o registrador da projecao 3D do Matplotlib.
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401

try:
    from PySide6 import QtCore, QtGui, QtQml, QtQuick, QtQuickWidgets, QtWidgets
    from PySide6.QtQuick import QQuickImageProvider, QSGRendererInterface

    GPU_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover - depende das bibliotecas locais.
    QtCore = QtGui = QtQml = QtQuick = QtQuickWidgets = QtWidgets = None
    QQuickImageProvider = QSGRendererInterface = None
    GPU_IMPORT_ERROR = exc


def normalize(vector: np.ndarray, axis: int = -1) -> np.ndarray:
    norm = np.linalg.norm(vector, axis=axis, keepdims=True)
    return vector / np.maximum(norm, 1e-12)


def smoothstep(edge0: float, edge1: float, value: np.ndarray) -> np.ndarray:
    span = np.maximum(np.asarray(edge1) - np.asarray(edge0), 1e-12)
    t = np.clip((value - edge0) / span, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def mix(color_a: Iterable[float], color_b: Iterable[float], amount: np.ndarray) -> np.ndarray:
    a = np.asarray(color_a, dtype=float)
    b = np.asarray(color_b, dtype=float)
    return a + (b - a) * amount[..., None]


def blur_field(field: np.ndarray, passes: int = 1, center_weight: float = 0.36) -> np.ndarray:
    """Suavizacao barata em grade esferica 2:1, com wrapping em longitude."""
    smoothed = np.asarray(field, dtype=float).copy()
    side_weight = (1.0 - center_weight) * 0.25

    for _ in range(max(0, passes)):
        north = np.vstack([smoothed[1:, :], smoothed[-1:, :]])
        south = np.vstack([smoothed[:1, :], smoothed[:-1, :]])
        west = np.roll(smoothed, 1, axis=1)
        east = np.roll(smoothed, -1, axis=1)
        smoothed = smoothed * center_weight + (north + south + west + east) * side_weight

    return smoothed


def rotate_vector(vector: np.ndarray, axis: np.ndarray, angle: float) -> np.ndarray:
    axis = normalize(np.asarray(axis, dtype=float))
    vector = np.asarray(vector, dtype=float)
    cos_a = np.cos(angle)
    sin_a = np.sin(angle)
    return (
        vector * cos_a
        + np.cross(axis, vector) * sin_a
        + axis * np.dot(vector, axis) * (1.0 - cos_a)
    )


@dataclass(frozen=True)
class AppConfig:
    map_width: int = 384
    map_height: int = 192
    num_plates: int = 16
    seed: int = 42
    dt_myr: float = 0.75
    interval_ms: int = 180
    globe_stride: int = 4


RESOLUTION_LEVELS = [
    ("rapida", 256, 128),
    ("padrao", 384, 192),
    ("alta", 512, 256),
    ("ultra", 768, 384),
]

SEA_LEVEL_MIN = -0.18
SEA_LEVEL_MAX = 0.50


def resolution_label(index: int) -> str:
    name, width, height = RESOLUTION_LEVELS[int(np.clip(index, 0, len(RESOLUTION_LEVELS) - 1))]
    return f"{name} {width}x{height}"


def default_resolution_index(width: int, height: int) -> int:
    for index, (_name, res_width, res_height) in enumerate(RESOLUTION_LEVELS):
        if width <= res_width and height <= res_height:
            return index
    return len(RESOLUTION_LEVELS) - 1


@dataclass
class Plate:
    plate_id: int
    seed: np.ndarray
    euler_axis: np.ndarray
    speed: float
    continentality: float
    density: float
    age_myr: float
    area_weight: float
    influence: float
    anisotropy_axis: np.ndarray
    anisotropy: float
    rough_axis: np.ndarray
    roughness: float
    rough_frequency: float
    rough_phase: float


@dataclass
class Craton:
    plate_id: int
    center: np.ndarray
    radius: float
    height: float
    shelf: float
    elongation: float = 1.0
    orientation: float = 0.0
    lobe_phase: float = 0.0
    edge_roughness: float = 0.16


@dataclass
class Hotspot:
    center: np.ndarray
    strength: float
    radius: float
    age_myr: float = 0.0


@dataclass
class HotspotTrack:
    plate_id: int
    center: np.ndarray
    strength: float
    radius: float
    age_myr: float = 0.0


class PlanetTectonics:
    """Modelo procedural de tectonica em uma esfera."""

    CONTACT_NONE = 0
    CONTACT_CONVERGENT = 1
    CONTACT_TRANSFORM = 2
    CONTACT_DIVERGENT = 3

    CONTACT_COLORS = {
        CONTACT_CONVERGENT: np.array([0.88, 0.12, 0.10]),
        CONTACT_TRANSFORM: np.array([0.98, 0.74, 0.14]),
        CONTACT_DIVERGENT: np.array([0.05, 0.72, 0.64]),
    }

    def __init__(
        self,
        width: int,
        height: int,
        num_plates: int,
        seed: int,
        dt_myr: float,
        sea_level_offset: float = 0.0,
    ):
        self.width = width
        self.height = height
        self.num_plates = num_plates
        self.seed = seed
        self.dt_myr = dt_myr
        self.sea_level_offset = sea_level_offset
        self.rng = np.random.default_rng(seed)
        self.time_myr = 0.0
        self.step_count = 0
        self.initial_plate_count = num_plates
        self.min_plates = max(8, int(round(num_plates * 0.65)))
        self.max_plates = max(num_plates + 5, int(round(num_plates * 1.35)))
        self.tectonic_events: list[str] = ["0.0 Ma - Pangeia inicial"]
        self.reference_sea_level: Optional[float] = None
        self.initial_mean_ocean_age: Optional[float] = None

        self._build_grid()
        self.pangea_center = self._random_unit_vectors(1)[0]
        self.plates = self._make_plates(num_plates)
        self._bias_plates_for_pangea()
        self.cratons = self._make_cratons()
        self.plate_palette = self._make_plate_palette()
        self.base_noise = self._fractal_noise([(5, 3, 1.0), (11, 6, 0.55), (23, 12, 0.28)])
        self.detail_noise = self._fractal_noise([(37, 18, 0.45), (73, 36, 0.25)])
        self.moisture_noise = self._fractal_noise([(9, 5, 0.8), (21, 10, 0.45), (45, 22, 0.2)])
        self.coast_warp_noise = self._fractal_noise([(7, 4, 0.85), (15, 8, 0.55), (31, 16, 0.26)])
        self.coast_detail_noise = self._fractal_noise([(29, 14, 0.55), (57, 28, 0.35), (113, 56, 0.15)])
        self.archipelago_noise = self._fractal_noise([(18, 9, 0.48), (43, 21, 0.33), (89, 44, 0.18)])

        self.plate_ids = np.zeros((height, width), dtype=np.int16)
        self.neighbor_plate_ids = np.zeros((height, width), dtype=np.int16)
        self.boundary_exact = np.zeros((height, width), dtype=bool)
        self.boundary_strength = np.zeros((height, width), dtype=float)
        self.boundary_type = np.zeros((height, width), dtype=np.uint8)
        self.boundary_stress = np.zeros((height, width), dtype=float)
        self.boundary_render_alpha = np.zeros((height, width), dtype=float)
        self.elevation = np.zeros((height, width), dtype=float)
        self.slope = np.zeros((height, width), dtype=float)
        self.orogeny_memory = np.zeros((height, width), dtype=float)
        self.hotspot_field = np.zeros((height, width), dtype=float)
        self.active_volcanism = np.zeros((height, width), dtype=float)
        self.seafloor_age = np.zeros((height, width), dtype=float)
        self.precipitation = np.zeros((height, width), dtype=float)
        self.temperature = np.zeros((height, width), dtype=float)
        self.river_flow = np.zeros((height, width), dtype=float)
        self.river_mask = np.zeros((height, width), dtype=float)
        self.delta_field = np.zeros((height, width), dtype=float)
        self.erosion_field = np.zeros((height, width), dtype=float)
        self.land_ice = np.zeros((height, width), dtype=float)
        self.sea_ice = np.zeros((height, width), dtype=float)
        self.base_rgb = np.zeros((height, width, 3), dtype=float)
        self.hotspots = self._make_hotspots()
        self.hotspot_tracks: list[HotspotTrack] = []
        self.stats = {}
        self.recompute()

    def _build_grid(self) -> None:
        self.lon = np.linspace(-np.pi, np.pi, self.width, endpoint=False)
        self.lat = np.linspace(-np.pi / 2, np.pi / 2, self.height)
        lon_grid, lat_grid = np.meshgrid(self.lon, self.lat)
        cos_lat = np.cos(lat_grid)

        self.lon_grid = lon_grid
        self.lat_grid = lat_grid
        self.lat_degrees = np.degrees(lat_grid)
        self.xyz = np.stack(
            [
                cos_lat * np.cos(lon_grid),
                cos_lat * np.sin(lon_grid),
                np.sin(lat_grid),
            ],
            axis=-1,
        )
        self.xyz_flat = self.xyz.reshape(-1, 3)
        self.xyz_flat_f32 = self.xyz_flat.astype(np.float32)
        # Cache para Chebyshev em _assign_plates (evita realocar a cada frame)
        self._lon_flat = lon_grid.ravel()[:, None].astype(np.float32)
        self._lat_flat = lat_grid.ravel()[:, None].astype(np.float32)

    def _random_unit_vectors(self, count: int) -> np.ndarray:
        z = self.rng.uniform(-1.0, 1.0, count)
        theta = self.rng.uniform(0.0, 2.0 * np.pi, count)
        radius = np.sqrt(np.maximum(0.0, 1.0 - z * z))
        return np.column_stack([radius * np.cos(theta), radius * np.sin(theta), z])

    def _distributed_seeds(self, count: int, weights: np.ndarray) -> np.ndarray:
        seeds = [self._random_unit_vectors(1)[0]]
        for _ in range(1, count):
            candidates = self._random_unit_vectors(800)
            dots = candidates @ np.asarray(seeds).T
            nearest_dot = np.max(dots, axis=1)
            spread_score = 1.0 - nearest_dot
            if len(seeds) > 6 and self.rng.random() < 0.38:
                # Microplacas reais surgem muitas vezes perto de bordas e arcos.
                # Escolher entre os melhores candidatos evita um mosaico
                # artificialmente regular sem deixar uma placa nascer sem area.
                top = np.argpartition(spread_score, -18)[-18:]
                probabilities = np.maximum(spread_score[top], 1e-5) ** 1.35
                probabilities /= probabilities.sum()
                chosen = int(self.rng.choice(top, p=probabilities))
            else:
                chosen = int(np.argmax(spread_score))
            seeds.append(candidates[chosen])
        return np.asarray(seeds)

    def _realistic_area_weights(self, count: int) -> np.ndarray:
        """Gera areas parecidas com a Terra usando distribuicao de Pareto (Power Law).
        Cria naturalmente algumas placas gigantes e varias pequenas.
        """
        weights = self.rng.pareto(1.25, size=count) + 0.15
        self.rng.shuffle(weights)
        weights /= weights.mean()
        return weights

    def _make_plates(self, count: int) -> list[Plate]:
        area_weights = self._realistic_area_weights(count)
        seeds = self._distributed_seeds(count, area_weights)
        plates = []

        for index, seed in enumerate(seeds):
            # Tendência de se afastar do centro da Pangeia (Supercontinent Breakup)
            away_vector = seed - self.pangea_center * np.dot(seed, self.pangea_center)
            if np.linalg.norm(away_vector) < 1e-4:
                away_vector = self._random_unit_vectors(1)[0]
                away_vector -= seed * np.dot(seed, away_vector)
            
            away_vector = normalize(away_vector)
            ideal_axis = normalize(np.cross(seed, away_vector))
            axis = normalize(0.65 * ideal_axis + 0.35 * self._random_unit_vectors(1)[0])

            area_weight = float(area_weights[index])
            influence = float(np.log(area_weight) * 0.046)
            roughness = float(self.rng.uniform(0.008, 0.024) * (1.20 - min(area_weight, 2.6) * 0.10))
            anisotropy = float(self.rng.uniform(0.018, 0.076) * (0.82 + min(area_weight, 3.0) * 0.11))
            
            continentality = float(np.clip(self.rng.beta(1.45, 1.85), 0.05, 0.95))
            plates.append(
                Plate(
                    plate_id=index,
                    seed=seed,
                    euler_axis=axis,
                    speed=float(self.rng.uniform(0.0015, 0.0095) / max(1.0, np.sqrt(area_weight))),
                    continentality=continentality,
                    density=float(3.25 - continentality * 0.45 + self.rng.normal(0.0, 0.04)),
                    age_myr=float(self.rng.uniform(15.0, 190.0)),
                    area_weight=area_weight,
                    influence=influence,
                    anisotropy_axis=normalize(self._random_unit_vectors(1)[0] + seed * 0.15),
                    anisotropy=anisotropy,
                    rough_axis=normalize(self._random_unit_vectors(1)[0]),
                    roughness=roughness,
                    rough_frequency=float(self.rng.uniform(4.5, 11.0)),
                    rough_phase=float(self.rng.uniform(0.0, 2.0 * np.pi)),
                )
            )

        return plates

    def _bias_plates_for_pangea(self) -> None:
        """Deixa placas sob a Pangeia mais continentais e o resto mais oceanico."""
        for plate in self.plates:
            angular_distance = float(np.arccos(np.clip(np.dot(plate.seed, self.pangea_center), -1.0, 1.0)))
            pangea_influence = max(0.0, 1.0 - angular_distance / 1.05)

            if pangea_influence > 0.0:
                plate.continentality = float(
                    np.clip(max(plate.continentality, 0.50 + pangea_influence * 0.34), 0.05, 0.96)
                )
                plate.density = float(np.clip(plate.density - pangea_influence * 0.16, 2.65, 3.35))
            else:
                plate.continentality = float(min(plate.continentality, self.rng.uniform(0.08, 0.34)))
                plate.density = float(np.clip(plate.density + self.rng.uniform(0.02, 0.12), 2.72, 3.35))

    def _craton_shape_params(self, micro: bool = False) -> tuple[float, float, float, float]:
        if micro:
            return (
                float(self.rng.uniform(0.52, 1.82)),
                float(self.rng.uniform(0.0, 2.0 * np.pi)),
                float(self.rng.uniform(0.0, 2.0 * np.pi)),
                float(self.rng.uniform(0.24, 0.46)),
            )

        return (
            float(self.rng.uniform(0.62, 1.62)),
            float(self.rng.uniform(0.0, 2.0 * np.pi)),
            float(self.rng.uniform(0.0, 2.0 * np.pi)),
            float(self.rng.uniform(0.13, 0.34)),
        )

    def _make_cratons(self) -> list[Craton]:
        craton_count = max(22, int(self.num_plates * 1.35))
        cratons = []
        east, north = self._pangea_tangent_basis()

        for index in range(craton_count):
            if index == 0:
                x_offset = y_offset = 0.0
                radius = self.rng.uniform(0.42, 0.54)
                height = self.rng.uniform(0.98, 1.36)
                shelf = self.rng.uniform(0.42, 0.60)
            else:
                # Uma Pangeia plausivel nao e circular: ela tem lobos,
                # margens irregulares e bacias internas.
                angle = self.rng.uniform(0.0, 2.0 * np.pi)
                distance = self.rng.beta(1.25, 1.72) * self.rng.uniform(0.38, 0.95)
                long_axis = self.rng.uniform(1.08, 1.55)
                short_axis = self.rng.uniform(0.58, 0.90)
                x_offset = np.cos(angle) * distance * long_axis
                y_offset = np.sin(angle) * distance * short_axis
                radius = self.rng.uniform(0.18, 0.36) * (1.12 - min(distance, 1.0) * 0.20)
                height = self.rng.uniform(0.48, 1.10) * (1.12 - min(distance, 1.0) * 0.18)
                shelf = self.rng.uniform(0.22, 0.48)

            center = normalize(self.pangea_center + east * x_offset + north * y_offset)
            center = self._perturb_vector(center, self.rng.uniform(0.0, 0.06))
            plate_index = self._nearest_plate_id(center)
            plate = self.plates[plate_index]
            shape = self._craton_shape_params(micro=False)
            cratons.append(
                Craton(
                    plate_index,
                    center,
                    float(radius * (0.92 + plate.continentality * 0.26)),
                    float(height * (0.86 + plate.continentality * 0.28)),
                    float(shelf),
                    *shape,
                )
            )

            if index > 0 and self.rng.random() < 0.22:
                micro_center = self._perturb_vector(center, self.rng.uniform(0.08, 0.22))
                micro_shape = self._craton_shape_params(micro=True)
                cratons.append(
                    Craton(
                        self._nearest_plate_id(micro_center),
                        micro_center,
                        radius * self.rng.uniform(0.38, 0.62),
                        height * self.rng.uniform(0.35, 0.68),
                        shelf * self.rng.uniform(0.45, 0.75),
                        *micro_shape,
                    )
                )

        return cratons

    def _pangea_tangent_basis(self) -> tuple[np.ndarray, np.ndarray]:
        reference = np.array([0.0, 0.0, 1.0])
        if abs(float(np.dot(reference, self.pangea_center))) > 0.86:
            reference = np.array([0.0, 1.0, 0.0])
        east = normalize(np.cross(reference, self.pangea_center))
        north = normalize(np.cross(self.pangea_center, east))
        rotation = self.rng.uniform(0.0, 2.0 * np.pi)
        rotated_east = normalize(east * np.cos(rotation) + north * np.sin(rotation))
        rotated_north = normalize(-east * np.sin(rotation) + north * np.cos(rotation))
        return rotated_east, rotated_north

    def _nearest_plate_id(self, point: np.ndarray) -> int:
        seeds = np.array([plate.seed for plate in self.plates])
        return int(np.argmax(seeds @ point))

    def _make_hotspots(self) -> list[Hotspot]:
        hotspot_count = max(4, min(8, self.num_plates // 2))
        hotspots = []
        for _ in range(hotspot_count):
            hotspots.append(
                Hotspot(
                    center=self._random_unit_vectors(1)[0],
                    strength=float(self.rng.uniform(0.20, 0.46)),
                    radius=float(self.rng.uniform(0.012, 0.025)),
                    age_myr=float(self.rng.uniform(0.0, 40.0)),
                )
            )
        return hotspots

    def _perturb_vector(self, base: np.ndarray, max_angle: float) -> np.ndarray:
        tangent = self._random_unit_vectors(1)[0]
        tangent -= base * np.dot(base, tangent)
        tangent = normalize(tangent)
        angle = self.rng.uniform(0.0, max_angle)
        return normalize(base * np.cos(angle) + tangent * np.sin(angle))

    def _fractal_noise(self, octaves: list[tuple[int, int, float]]) -> np.ndarray:
        total = np.zeros((self.height, self.width), dtype=float)
        amplitude_sum = 0.0
        for cells_x, cells_y, amplitude in octaves:
            total += self._value_noise(cells_x, cells_y) * amplitude
            amplitude_sum += amplitude
        total /= max(amplitude_sum, 1e-12)
        total -= total.mean()
        total /= max(total.std(), 1e-12)
        return total

    def _value_noise(self, cells_x: int, cells_y: int) -> np.ndarray:
        coarse = self.rng.normal(0.0, 1.0, (cells_y, cells_x))

        target_x = np.linspace(0.0, cells_x, self.width, endpoint=False)
        x0 = np.floor(target_x).astype(int) % cells_x
        x1 = (x0 + 1) % cells_x
        tx = smoothstep(0.0, 1.0, target_x - np.floor(target_x))

        target_y = np.linspace(0.0, cells_y - 1, self.height)
        y0 = np.floor(target_y).astype(int)
        y1 = np.clip(y0 + 1, 0, cells_y - 1)
        ty = smoothstep(0.0, 1.0, target_y - np.floor(target_y))

        v00 = coarse[y0[:, None], x0[None, :]]
        v10 = coarse[y0[:, None], x1[None, :]]
        v01 = coarse[y1[:, None], x0[None, :]]
        v11 = coarse[y1[:, None], x1[None, :]]

        top = v00 * (1.0 - tx)[None, :] + v10 * tx[None, :]
        bottom = v01 * (1.0 - tx)[None, :] + v11 * tx[None, :]
        return top * (1.0 - ty)[:, None] + bottom * ty[:, None]

    def step(self, steps: int = 1) -> None:
        for _ in range(steps):
            for plate in self.plates:
                angle = plate.speed * self.dt_myr
                plate.seed = normalize(rotate_vector(plate.seed, plate.euler_axis, angle))
                plate.anisotropy_axis = normalize(
                    rotate_vector(plate.anisotropy_axis, plate.euler_axis, angle)
                )
                plate.rough_axis = normalize(rotate_vector(plate.rough_axis, plate.euler_axis, angle))
                plate.age_myr = min(240.0, plate.age_myr + self.dt_myr * 0.35)

            for craton in self.cratons:
                plate = self.plates[craton.plate_id]
                angle = plate.speed * self.dt_myr
                craton.center = normalize(rotate_vector(craton.center, plate.euler_axis, angle))
                craton.orientation = (craton.orientation + angle * 0.35) % (2.0 * np.pi)

            self.time_myr += self.dt_myr
            self.step_count += 1
            self._resolve_plate_spacing()
            self._age_hotspots()
            if self.step_count % 18 == 0:
                self._maybe_reorganize_plates()

        self.recompute()

    def change_plate_directions(self) -> None:
        """Sorteia novos pólos de Euler (direções de movimento) para todas as placas dinamicamente."""
        for plate in self.plates:
            new_axis = normalize(self._random_unit_vectors(1)[0])
            plate.euler_axis = normalize(0.4 * plate.euler_axis + 0.6 * new_axis)

    def _age_hotspots(self) -> None:
        new_tracks = []
        if self.step_count % 1 == 0:
            for hotspot in self.hotspots:
                plate_id = self._nearest_plate_id(hotspot.center)
                new_tracks.append(
                    HotspotTrack(
                        plate_id=plate_id,
                        center=hotspot.center.copy(),
                        strength=hotspot.strength * self.rng.uniform(0.55, 0.95),
                        radius=hotspot.radius * self.rng.uniform(0.70, 1.15),
                    )
                )

        for hotspot in self.hotspots:
            hotspot.age_myr += self.dt_myr

        active_tracks = []
        for track in self.hotspot_tracks + new_tracks:
            if track.plate_id >= len(self.plates):
                track.plate_id = self._nearest_plate_id(track.center)
            plate = self.plates[track.plate_id]
            track.center = normalize(rotate_vector(track.center, plate.euler_axis, plate.speed * self.dt_myr))
            track.age_myr += self.dt_myr
            if track.age_myr <= 115.0 and track.strength * np.exp(-track.age_myr / 52.0) > 0.015:
                active_tracks.append(track)
        self.hotspot_tracks = active_tracks[-180:]

    def _resolve_plate_spacing(self) -> None:
        if len(self.plates) < 2:
            return

        # Mantem os centros dinamicos das placas separados. Sem isso, dois
        # polos de placa podem cruzar antes de uma captura/fusao tectonica,
        # criando a aparencia de uma placa entrando dentro da outra.
        target_angle = float(np.clip(0.92 / np.sqrt(len(self.plates)), 0.16, 0.28))

        for _ in range(2):
            seeds = np.array([plate.seed for plate in self.plates])
            dots = np.clip(seeds @ seeds.T, -1.0, 1.0)
            close_pairs = np.argwhere(np.triu(dots > np.cos(target_angle), k=1))
            if len(close_pairs) == 0:
                break

            for left, right in close_pairs:
                left_seed = self.plates[left].seed
                right_seed = self.plates[right].seed
                dot = float(np.clip(np.dot(left_seed, right_seed), -1.0, 1.0))
                angle = float(np.arccos(dot))
                if angle >= target_angle:
                    continue

                deficit = (target_angle - angle) * 0.34
                left_weight = self.plates[right].area_weight / (
                    self.plates[left].area_weight + self.plates[right].area_weight
                )
                right_weight = 1.0 - left_weight

                left_tangent = normalize(left_seed * dot - right_seed)
                right_tangent = normalize(right_seed * dot - left_seed)
                self._nudge_plate_system(left, left_tangent, deficit * left_weight)
                self._nudge_plate_system(right, right_tangent, deficit * right_weight)

    def _nudge_plate_system(self, plate_id: int, tangent: np.ndarray, angle: float) -> None:
        if angle <= 1e-9:
            return

        old_seed = self.plates[plate_id].seed.copy()
        new_seed = normalize(old_seed * np.cos(angle) + tangent * np.sin(angle))
        rotation_axis = np.cross(old_seed, new_seed)
        axis_norm = np.linalg.norm(rotation_axis)
        if axis_norm <= 1e-12:
            return

        rotation_axis /= axis_norm
        rotation_angle = float(np.arccos(np.clip(np.dot(old_seed, new_seed), -1.0, 1.0)))
        plate = self.plates[plate_id]
        plate.seed = new_seed
        plate.anisotropy_axis = normalize(rotate_vector(plate.anisotropy_axis, rotation_axis, rotation_angle))
        plate.rough_axis = normalize(rotate_vector(plate.rough_axis, rotation_axis, rotation_angle))

        for craton in self.cratons:
            if craton.plate_id == plate_id:
                craton.center = normalize(rotate_vector(craton.center, rotation_axis, rotation_angle))

    def _maybe_reorganize_plates(self) -> None:
        # Na Terra, rearranjos de placas sao episodicos: a maior parte do
        # tempo as placas apenas se movem; raramente uma microplaca e capturada
        # ou uma placa grande racha em duas.
        split_chance = 0.13 if len(self.plates) < self.max_plates else 0.0
        merge_chance = 0.09 if len(self.plates) > self.min_plates else 0.0
        roll = self.rng.random()

        if roll < split_chance:
            self._split_plate()
            self.recompute()
        elif roll < split_chance + merge_chance:
            self._merge_plates()
            self.recompute()

    def _split_plate(self) -> None:
        plate_area = np.bincount(self.plate_ids.ravel(), minlength=len(self.plates)).astype(float)
        if plate_area.sum() <= 0:
            plate_area = np.array([plate.area_weight for plate in self.plates], dtype=float)

        threshold = np.quantile(plate_area, 0.58)
        candidates = np.flatnonzero(plate_area >= threshold)
        if len(candidates) == 0:
            return

        probabilities = plate_area[candidates] / max(plate_area[candidates].sum(), 1.0)
        parent_id = int(self.rng.choice(candidates, p=probabilities))
        parent = self.plates[parent_id]
        child_id = len(self.plates)
        child_seed = self._perturb_vector(parent.seed, self.rng.uniform(0.10, 0.24))
        inherited_axis = normalize(parent.euler_axis + self.rng.normal(0.0, 0.22, 3))
        child_share = float(self.rng.uniform(0.22, 0.38))
        parent.area_weight = max(0.25, parent.area_weight * (1.0 - child_share * 0.55))
        parent.influence = float(np.log(parent.area_weight) * 0.046)

        child = Plate(
            plate_id=child_id,
            seed=child_seed,
            euler_axis=inherited_axis,
            speed=float(np.clip(parent.speed * self.rng.uniform(0.78, 1.24), 0.0012, 0.0105)),
            continentality=float(np.clip(parent.continentality + self.rng.normal(0.0, 0.12), 0.04, 0.96)),
            density=float(np.clip(parent.density + self.rng.normal(0.0, 0.06), 2.65, 3.35)),
            age_myr=float(max(2.0, parent.age_myr * self.rng.uniform(0.18, 0.55))),
            area_weight=max(0.16, parent.area_weight * child_share),
            influence=0.0,
            anisotropy_axis=normalize(parent.anisotropy_axis + self.rng.normal(0.0, 0.35, 3)),
            anisotropy=float(np.clip(parent.anisotropy * self.rng.uniform(0.85, 1.35), 0.008, 0.08)),
            rough_axis=normalize(self._random_unit_vectors(1)[0]),
            roughness=float(np.clip(parent.roughness * self.rng.uniform(0.9, 1.55), 0.006, 0.038)),
            rough_frequency=float(self.rng.uniform(6.0, 15.0)),
            rough_phase=float(self.rng.uniform(0.0, 2.0 * np.pi)),
        )
        child.influence = float(np.log(child.area_weight) * 0.046)
        self.plates.append(child)

        if self.rng.random() < 0.65:
            shape = self._craton_shape_params(micro=True)
            self.cratons.append(
                Craton(
                    child.plate_id,
                    self._perturb_vector(child.seed, self.rng.uniform(0.04, 0.18)),
                    float(self.rng.uniform(0.08, 0.20)),
                    float(self.rng.uniform(0.18, 0.58)),
                    float(self.rng.uniform(0.07, 0.20)),
                    *shape,
                )
            )

        self.num_plates = len(self.plates)
        self.plate_palette = self._make_plate_palette()
        self._record_tectonic_event(f"split: P{parent_id} gerou P{child_id}")

    def _merge_plates(self) -> None:
        if len(self.plates) <= self.min_plates:
            return

        seeds = np.array([plate.seed for plate in self.plates])
        dots = np.clip(seeds @ seeds.T, -1.0, 1.0)
        np.fill_diagonal(dots, -2.0)
        area = np.bincount(self.plate_ids.ravel(), minlength=len(self.plates)).astype(float)
        area = np.maximum(area, 1.0)
        closeness = (dots + 1.0) * 0.5
        small_pair_bias = 1.0 / np.sqrt(area[:, None] * area[None, :])
        score = closeness * (0.65 + small_pair_bias / max(small_pair_bias.max(), 1e-12))
        left, right = np.unravel_index(int(np.argmax(score)), score.shape)
        if left == right:
            return

        survivor, removed = (left, right) if area[left] >= area[right] else (right, left)
        survivor_plate = self.plates[survivor]
        removed_plate = self.plates[removed]
        survivor_plate.seed = normalize(
            survivor_plate.seed * survivor_plate.area_weight
            + removed_plate.seed * removed_plate.area_weight * 0.55
        )
        survivor_plate.euler_axis = normalize(
            survivor_plate.euler_axis * 0.75 + removed_plate.euler_axis * 0.25
        )
        survivor_plate.speed = float((survivor_plate.speed * 0.82 + removed_plate.speed * 0.18) * 0.96)
        survivor_plate.area_weight += removed_plate.area_weight * 0.55
        survivor_plate.influence = float(np.log(survivor_plate.area_weight) * 0.046)
        survivor_plate.age_myr = max(survivor_plate.age_myr, removed_plate.age_myr)
        survivor_plate.continentality = float(
            np.clip(survivor_plate.continentality * 0.8 + removed_plate.continentality * 0.2, 0.04, 0.96)
        )

        new_survivor = survivor - 1 if survivor > removed else survivor
        for craton in self.cratons:
            if craton.plate_id == removed:
                craton.plate_id = new_survivor
            elif craton.plate_id > removed:
                craton.plate_id -= 1

        for track in self.hotspot_tracks:
            if track.plate_id == removed:
                track.plate_id = new_survivor
            elif track.plate_id > removed:
                track.plate_id -= 1

        del self.plates[removed]
        for index, plate in enumerate(self.plates):
            plate.plate_id = index

        self.num_plates = len(self.plates)
        self.plate_palette = self._make_plate_palette()
        self._record_tectonic_event(f"merge: P{removed} incorporada por P{survivor}")

    def _record_tectonic_event(self, message: str) -> None:
        event = f"{self.time_myr:.1f} Ma - {message}"
        self.tectonic_events.append(event)
        self.tectonic_events = self.tectonic_events[-8:]

    def recompute(self) -> None:
        pair_types, pair_stress = self._pair_boundary_physics()
        self._assign_plates(pair_types, pair_stress)
        self._build_elevation()
        self.base_rgb = self._render_base_rgb()
        self.stats = self._make_stats()

    def _update_persistent_geology(
        self,
        collisional_mountains: np.ndarray,
        subduction_arc: np.ndarray,
        island_arc: np.ndarray,
    ) -> None:
        active_orogeny = np.clip(collisional_mountains * 0.95 + subduction_arc * 0.55 + island_arc * 0.30, 0.0, 1.8)
        # Montanhas erodem em dezenas/centenas de milhoes de anos, nao em
        # um frame. A memoria decai lentamente e acumula novas fases orogenicas.
        decay = np.exp(-self.dt_myr / 95.0)
        self.orogeny_memory = np.maximum(self.orogeny_memory * decay, active_orogeny)

        hotspot_now = self._hotspot_activity_field()
        hotspot_decay = np.exp(-self.dt_myr / 62.0)
        self.hotspot_field = np.maximum(self.hotspot_field * hotspot_decay, hotspot_now)
        
        # Volcanismo ativo instantâneo para formar o "Círculo de Fogo" em zonas de subducção
        self.active_volcanism = np.clip(subduction_arc * 0.85 + island_arc * 1.15, 0.0, 1.0)

    def _hotspot_activity_field(self) -> np.ndarray:
        N = self.height * self.width
        field = np.zeros(N, dtype=np.float32)
        xyz_f32 = self.xyz_flat_f32

        # Hotspots — float32 com culling espacial
        if self.hotspots:
            centers = np.array([h.center for h in self.hotspots], dtype=np.float32)
            radii = np.array([h.radius for h in self.hotspots], dtype=np.float32)
            strengths = np.array([h.strength for h in self.hotspots], dtype=np.float32)
            cos_all = xyz_f32 @ centers.T  # (N, H)
            for i in range(len(self.hotspots)):
                cutoff = np.cos(np.float32(min(float(radii[i]) * 2.8 * 3.0, np.pi)))
                mask = cos_all[:, i] > cutoff
                if not mask.any():
                    continue
                cos_a = np.clip(cos_all[mask, i], np.float32(-1.0), np.float32(1.0))
                chord = np.sqrt(np.float32(2.0) * (np.float32(1.0) - cos_a))
                r = radii[i]
                cone = np.exp(-((chord / r) ** np.float32(2.8))) * strengths[i]
                swell = np.exp(-((chord / (r * np.float32(2.8))) ** np.float32(2.0))) * strengths[i] * np.float32(0.18)
                field[mask] += cone + swell

        # Tracks — float32 com culling espacial
        if self.hotspot_tracks:
            t_centers = np.array([t.center for t in self.hotspot_tracks], dtype=np.float32)
            t_radii = np.array([t.radius for t in self.hotspot_tracks], dtype=np.float32)
            t_strengths = np.array([t.strength for t in self.hotspot_tracks], dtype=np.float32)
            t_ages = np.array([t.age_myr for t in self.hotspot_tracks], dtype=np.float32)
            age_factors = np.exp(-t_ages / np.float32(52.0))
            cos_all_t = xyz_f32 @ t_centers.T  # (N, T)
            for i in range(len(self.hotspot_tracks)):
                cutoff = np.cos(np.float32(min(float(t_radii[i]) * 2.2 * 3.0, np.pi)))
                mask = cos_all_t[:, i] > cutoff
                if not mask.any():
                    continue
                cos_a = np.clip(cos_all_t[mask, i], np.float32(-1.0), np.float32(1.0))
                chord = np.sqrt(np.float32(2.0) * (np.float32(1.0) - cos_a))
                r = t_radii[i]
                af = age_factors[i]
                seamount = np.exp(-((chord / r) ** np.float32(2.4))) * t_strengths[i] * af
                apron = np.exp(-((chord / (r * np.float32(2.2))) ** np.float32(2.1))) * t_strengths[i] * af * np.float32(0.12)
                field[mask] += seamount + apron

        return np.clip(field.reshape(self.height, self.width).astype(float), 0.0, 1.4)

    def _pair_boundary_physics(self) -> tuple[np.ndarray, np.ndarray]:
        count = len(self.plates)
        seeds = np.array([plate.seed for plate in self.plates])
        velocities = np.array(
            [np.cross(plate.euler_axis, plate.seed) * plate.speed for plate in self.plates]
        )

        direction = normalize(seeds[None, :, :] - seeds[:, None, :], axis=2)
        relative = velocities[None, :, :] - velocities[:, None, :]
        normal_velocity = np.sum(relative * direction, axis=2)
        tangential_vector = relative - normal_velocity[..., None] * direction
        tangential = np.linalg.norm(tangential_vector, axis=2)
        pair_stress = np.abs(normal_velocity) + tangential * 0.7

        pair_types = np.full((count, count), self.CONTACT_DIVERGENT, dtype=np.uint8)
        pair_types[normal_velocity < -0.00025] = self.CONTACT_CONVERGENT
        pair_types[tangential > np.abs(normal_velocity) * 1.55] = self.CONTACT_TRANSFORM
        np.fill_diagonal(pair_types, self.CONTACT_NONE)
        np.fill_diagonal(pair_stress, 0.0)

        return pair_types, pair_stress

    def _local_boundary_physics(
        self,
        pair_types: np.ndarray,
        pair_stress: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Classifica contatos no ponto real da esfera, nao so entre centros de placa."""
        plate_ids = self.plate_ids
        neighbor_ids = self.neighbor_plate_ids
        seeds = np.array([plate.seed for plate in self.plates])
        axes = np.array([plate.euler_axis for plate in self.plates])
        speeds = np.array([plate.speed for plate in self.plates])

        local_axes = axes[plate_ids]
        neighbor_axes = axes[neighbor_ids]
        local_velocity = np.cross(local_axes, self.xyz) * speeds[plate_ids][..., None]
        neighbor_velocity = np.cross(neighbor_axes, self.xyz) * speeds[neighbor_ids][..., None]
        relative_velocity = neighbor_velocity - local_velocity

        contact_normal = seeds[neighbor_ids] - seeds[plate_ids]
        contact_normal -= self.xyz * np.sum(contact_normal * self.xyz, axis=2, keepdims=True)
        contact_normal = normalize(contact_normal)

        normal_velocity = np.sum(relative_velocity * contact_normal, axis=2)
        tangential_vector = relative_velocity - normal_velocity[..., None] * contact_normal
        tangential_velocity = np.linalg.norm(tangential_vector, axis=2)

        local_stress = np.abs(normal_velocity) + tangential_velocity * 0.72
        local_types = np.full(plate_ids.shape, self.CONTACT_DIVERGENT, dtype=np.uint8)
        local_types[normal_velocity < -0.00018] = self.CONTACT_CONVERGENT
        local_types[tangential_velocity > np.maximum(np.abs(normal_velocity) * 1.42, 0.00016)] = (
            self.CONTACT_TRANSFORM
        )

        same_plate = plate_ids == neighbor_ids
        fallback_types = pair_types[plate_ids, neighbor_ids]
        fallback_stress = pair_stress[plate_ids, neighbor_ids]
        boundary_influence = smoothstep(0.015, 0.18, self.boundary_strength)

        blended_types = np.where(boundary_influence > 0.0, local_types, fallback_types).astype(np.uint8)
        blended_types = np.where(same_plate, self.CONTACT_NONE, blended_types).astype(np.uint8)
        blended_stress = fallback_stress * (1.0 - boundary_influence) + local_stress * boundary_influence
        blended_stress = np.where(same_plate, 0.0, blended_stress)
        return blended_types, blended_stress

    def _assign_plates(self, pair_types: np.ndarray, pair_stress: np.ndarray) -> None:
        seeds = np.array([plate.seed for plate in self.plates])
        dots = self.xyz_flat @ seeds.T
        scores = dots.copy()

        influences = np.array([plate.influence for plate in self.plates])
        anisotropy_axes = np.array([plate.anisotropy_axis for plate in self.plates], dtype=np.float32)
        anisotropy = np.array([plate.anisotropy for plate in self.plates], dtype=np.float32)
        rough_axes = np.array([plate.rough_axis for plate in self.plates], dtype=np.float32)
        roughness = np.array([plate.roughness for plate in self.plates], dtype=np.float32)
        rough_frequency = np.array([plate.rough_frequency for plate in self.plates], dtype=np.float32)
        rough_phase = np.array([plate.rough_phase for plate in self.plates], dtype=np.float32)

        # Matmuls em float32 — ~2x mais rapido que float64
        axis_projection = self.xyz_flat_f32 @ anisotropy_axes.T
        rough_projection = self.xyz_flat_f32 @ rough_axes.T
        scores += influences[None, :]
        scores += (anisotropy[None, :] * (axis_projection * axis_projection - np.float32(0.32))).astype(float)
        scores += (roughness[None, :] * np.sin(
            rough_projection * rough_frequency[None, :] * np.float32(np.pi) + rough_phase[None, :]
        )).astype(float)

        top2 = np.argpartition(scores, -2, axis=1)[:, -2:]
        top_scores = np.take_along_axis(scores, top2, axis=1)
        swap = top_scores[:, 0] > top_scores[:, 1]
        nearest = np.where(swap, top2[:, 0], top2[:, 1])
        second = np.where(swap, top2[:, 1], top2[:, 0])
        best_dot = scores[np.arange(scores.shape[0]), nearest]
        second_dot = scores[np.arange(scores.shape[0]), second]
        margin = best_dot - second_dot

        counts = np.bincount(nearest, minlength=len(self.plates))
        missing = np.flatnonzero(counts == 0)
        if len(missing):
            rescue_cells = max(10, scores.shape[0] // max(len(self.plates) * 260, 1))
            for plate_id in missing:
                candidates = np.argpartition(scores[:, plate_id], -rescue_cells)[-rescue_cells:]
                previous_owner = nearest[candidates].copy()
                nearest[candidates] = plate_id
                second[candidates] = previous_owner
                margin[candidates] = 0.0

        self.plate_ids = nearest.reshape(self.height, self.width).astype(np.int16)
        self.plate_ids = self._smooth_plate_regions(self.plate_ids)
        second_ids = second.reshape(self.height, self.width).astype(np.int16)
        second_ids = self._repair_neighbor_ids(second_ids, scores)
        self.neighbor_plate_ids = self._direct_neighbor_ids(self.plate_ids, second_ids)
        margin_grid = margin.reshape(self.height, self.width)

        self.boundary_strength = np.clip(np.exp(-margin_grid / 0.021), 0.0, 1.0)
        self.boundary_type, self.boundary_stress = self._local_boundary_physics(pair_types, pair_stress)

        east_boundary = self.plate_ids != np.roll(self.plate_ids, -1, axis=1)
        north_boundary = self.plate_ids != np.roll(self.plate_ids, -1, axis=0)
        north_boundary[-1, :] = False
        self.boundary_exact = (
            east_boundary
            | np.roll(east_boundary, 1, axis=1)
            | north_boundary
            | np.roll(north_boundary, 1, axis=0)
        )
        self._update_boundary_render_alpha()

    def _smooth_plate_regions(self, plate_ids: np.ndarray, passes: int = 2) -> np.ndarray:
        smoothed = plate_ids.copy()
        for _ in range(passes):
            north = np.vstack([smoothed[:1, :], smoothed[:-1, :]])
            south = np.vstack([smoothed[1:, :], smoothed[-1:, :]])
            west = np.roll(smoothed, 1, axis=1)
            east = np.roll(smoothed, -1, axis=1)
            northwest = np.roll(north, 1, axis=1)
            northeast = np.roll(north, -1, axis=1)
            southwest = np.roll(south, 1, axis=1)
            southeast = np.roll(south, -1, axis=1)
            neighbors = np.stack([north, south, west, east, northwest, northeast, southwest, southeast])

            mode_id = smoothed.copy()
            mode_count = np.zeros(smoothed.shape, dtype=np.int16)
            current_count = np.sum(neighbors == smoothed, axis=0)

            for plate_id in np.unique(smoothed):
                count = np.sum(neighbors == plate_id, axis=0)
                replace = count > mode_count
                mode_count = np.where(replace, count, mode_count)
                mode_id = np.where(replace, plate_id, mode_id)

            replace_mask = (mode_count >= 5) | ((mode_count >= 4) & (current_count <= 3))
            smoothed = np.where(replace_mask, mode_id, smoothed).astype(np.int16)

        return smoothed

    def _repair_neighbor_ids(self, second_ids: np.ndarray, scores: np.ndarray) -> np.ndarray:
        repaired = second_ids.copy()
        same = repaired == self.plate_ids
        if np.any(same):
            flat_scores = scores.copy()
            flat_plate_ids = self.plate_ids.ravel()
            flat_scores[np.arange(flat_scores.shape[0]), flat_plate_ids] = -np.inf
            repaired.ravel()[same.ravel()] = np.argmax(flat_scores[same.ravel()], axis=1)
        return repaired.astype(np.int16)

    def _direct_neighbor_ids(self, plate_ids: np.ndarray, fallback: np.ndarray) -> np.ndarray:
        neighbor_ids = fallback.copy()
        candidates = [
            np.roll(plate_ids, -1, axis=1),
            np.roll(plate_ids, 1, axis=1),
            np.vstack([plate_ids[1:, :], plate_ids[-1:, :]]),
            np.vstack([plate_ids[:1, :], plate_ids[:-1, :]]),
        ]

        for candidate in candidates:
            different = candidate != plate_ids
            neighbor_ids = np.where(different, candidate, neighbor_ids)
        return neighbor_ids.astype(np.int16)

    def _update_boundary_render_alpha(self) -> None:
        exact = self.boundary_exact.astype(float)
        halo = np.maximum.reduce(
            [
                np.roll(self.boundary_exact, 1, axis=1),
                np.roll(self.boundary_exact, -1, axis=1),
                np.vstack([self.boundary_exact[:1, :], self.boundary_exact[:-1, :]]),
                np.vstack([self.boundary_exact[1:, :], self.boundary_exact[-1:, :]]),
            ]
        ).astype(float)
        self.boundary_render_alpha = np.maximum(exact, halo * 0.38)

    def _effective_ocean_age(
        self,
        local_age: np.ndarray,
        oceanic: np.ndarray,
        divergent: np.ndarray,
        subduction_margin: np.ndarray,
        ocean_ocean_subduction: np.ndarray,
    ) -> np.ndarray:
        ridge_source = divergent * oceanic
        ridge_proximity = blur_field(ridge_source, passes=10, center_weight=0.42)
        ridge_proximity /= max(float(ridge_proximity.max()), 1e-12)
        young_crust = smoothstep(0.015, 0.34, ridge_proximity)

        trench_source = (subduction_margin + ocean_ocean_subduction) * oceanic
        trench_proximity = blur_field(trench_source, passes=6, center_weight=0.44)
        trench_proximity /= max(float(trench_proximity.max()), 1e-12)
        old_near_trenches = smoothstep(0.04, 0.30, trench_proximity)

        effective_age = (
            local_age * (1.0 - young_crust * 0.82)
            + young_crust * 0.035
            + old_near_trenches * 0.16
        )
        effective_age = np.clip(effective_age, 0.025, 1.0)
        self.seafloor_age = np.where(oceanic > 0.35, effective_age, 0.0)
        return effective_age

    def _compute_climate_fields(self, elevation: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        latitude = np.abs(self.lat_degrees)
        positive_height = np.maximum(elevation, 0.0)
        temperature = np.clip(1.10 - latitude / 86.0 - positive_height * 0.34, 0.0, 1.0)

        tropical_rain = 0.48 * np.exp(-(latitude / 22.0) ** 2)
        mid_latitude_rain = 0.30 * np.exp(-((latitude - 55.0) / 18.0) ** 2)
        subtropical_dry = 0.24 * np.exp(-((latitude - 28.0) / 10.0) ** 2)
        nearby_ocean = blur_field((elevation <= 0.0).astype(float), passes=6, center_weight=0.50)

        gy, gx = np.gradient(elevation)
        wind_x = np.where(latitude < 30.0, -1.0, np.where(latitude < 60.0, 1.0, -0.55))
        wind_y = np.where(self.lat_degrees >= 0.0, -0.18, 0.18)
        windward_slope = np.maximum(0.0, gx * wind_x + gy * wind_y)
        leeward_slope = np.maximum(0.0, -(gx * wind_x + gy * wind_y))
        rain_shadow = blur_field(leeward_slope * smoothstep(0.18, 1.20, positive_height), passes=5)

        precipitation = (
            0.20
            + tropical_rain
            + mid_latitude_rain
            - subtropical_dry
            + nearby_ocean * 0.21
            + windward_slope * 5.2
            - rain_shadow * 2.2
            + self.moisture_noise * 0.075
        )
        precipitation *= 0.44 + temperature * 0.76
        precipitation = np.clip(precipitation, 0.0, 1.0)

        self.temperature = temperature
        self.precipitation = precipitation
        return precipitation, temperature

    def _build_river_fields(
        self,
        elevation: np.ndarray,
        precipitation: np.ndarray,
        temperature: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        source = (
            precipitation
            * smoothstep(0.025, 0.34, elevation)
            * smoothstep(0.06, 0.58, temperature)
        )
        source = np.where(elevation > 0.0, source, 0.0)

        east_e = np.roll(elevation, -1, axis=1)
        west_e = np.roll(elevation, 1, axis=1)
        north_e = np.vstack([elevation[1:, :], elevation[-1:, :]])
        south_e = np.vstack([elevation[:1, :], elevation[:-1, :]])
        drops = np.stack(
            [
                elevation - east_e,
                elevation - west_e,
                elevation - north_e,
                elevation - south_e,
            ],
            axis=0,
        )
        best_direction = np.argmax(drops, axis=0)
        downhill = np.max(drops, axis=0) > 0.0025

        moving = source.copy()
        accumulation = source.copy()
        for _ in range(30):
            transfer = moving * 0.64 * downhill
            to_east = np.where(best_direction == 0, transfer, 0.0)
            to_west = np.where(best_direction == 1, transfer, 0.0)
            to_north = np.where(best_direction == 2, transfer, 0.0)
            to_south = np.where(best_direction == 3, transfer, 0.0)

            received = np.roll(to_east, 1, axis=1) + np.roll(to_west, -1, axis=1)
            received[1:, :] += to_north[:-1, :]
            received[:-1, :] += to_south[1:, :]
            accumulation += received
            moving = np.where(elevation > -0.015, received, 0.0)

        land_flow = np.where(elevation > 0.0, accumulation, 0.0)
        active_flow = land_flow[land_flow > 0.0]
        threshold = float(np.quantile(active_flow, 0.90)) if active_flow.size else 1.0
        threshold = max(threshold, 1e-6)
        gy, gx = np.gradient(elevation)
        slope = np.sqrt(gx * gx + gy * gy)
        river_mask = smoothstep(threshold, threshold * 3.3, land_flow) * smoothstep(0.006, 0.030, slope)

        coastal_water = np.where(elevation <= 0.08, accumulation, 0.0)
        coast = (
            smoothstep(-0.09, 0.035, elevation)
            * (1.0 - smoothstep(0.05, 0.18, elevation))
            * blur_field((elevation > 0.0).astype(float), passes=2)
        )
        delta_field = smoothstep(threshold * 0.75, threshold * 2.8, coastal_water) * coast
        return accumulation, np.clip(river_mask, 0.0, 1.0), np.clip(delta_field, 0.0, 1.0)

    def _apply_surface_processes(
        self,
        elevation: np.ndarray,
        shelf: np.ndarray,
        orogenic_signal: np.ndarray,
    ) -> np.ndarray:
        precipitation, temperature = self._compute_climate_fields(elevation)
        river_flow, river_mask, delta_field = self._build_river_fields(elevation, precipitation, temperature)

        gy, gx = np.gradient(elevation)
        local_slope = np.sqrt(gx * gx + gy * gy)
        wet_weathering = precipitation * smoothstep(0.04, 0.62, elevation)
        frost_cracking = smoothstep(0.46, 0.80, 1.0 - temperature) * smoothstep(0.12, 1.10, elevation)
        fluvial_cutting = river_mask * smoothstep(0.006, 0.050, local_slope)
        tectonic_relief = 0.48 + 0.52 * smoothstep(0.04, 1.35, orogenic_signal)

        erosion = (
            wet_weathering * local_slope * 1.70
            + frost_cracking * local_slope * 0.85
            + fluvial_cutting * 0.060
        ) * tectonic_relief
        erosion = np.clip(erosion, 0.0, 0.085)

        lowlands = smoothstep(-0.24, 0.08, elevation) * (1.0 - smoothstep(0.10, 0.46, elevation))
        sediment = blur_field(erosion, passes=5, center_weight=0.46) * (0.18 + shelf * 1.05) * lowlands
        adjusted = elevation - erosion + sediment + delta_field * 0.065

        self.river_flow = river_flow
        self.river_mask = river_mask
        self.delta_field = delta_field
        self.erosion_field = erosion
        return adjusted

    def _build_elevation(self) -> None:
        plate_continentality = np.array([plate.continentality for plate in self.plates])
        plate_age = np.array([plate.age_myr for plate in self.plates])
        plate_density = np.array([plate.density for plate in self.plates])
        local_continentality = plate_continentality[self.plate_ids]
        neighbor_continentality = plate_continentality[self.neighbor_plate_ids]
        local_age = plate_age[self.plate_ids] / 240.0
        local_density = plate_density[self.plate_ids]
        neighbor_density = plate_density[self.neighbor_plate_ids]

        continent_field = self._continent_field()
        stress = np.clip(self.boundary_stress * 150.0, 0.0, 1.0)
        boundary = self.boundary_strength

        convergent = (self.boundary_type == self.CONTACT_CONVERGENT).astype(float) * boundary
        transform = (self.boundary_type == self.CONTACT_TRANSFORM).astype(float) * boundary
        divergent = (self.boundary_type == self.CONTACT_DIVERGENT).astype(float) * boundary

        local_continent = smoothstep(0.48, 0.78, local_continentality)
        neighbor_continent = smoothstep(0.48, 0.78, neighbor_continentality)
        max_continent = np.maximum(local_continent, neighbor_continent)
        min_continent = np.minimum(local_continent, neighbor_continent)
        continental_collision = convergent * min_continent * smoothstep(0.48, 0.82, continent_field)
        subduction_margin = convergent * max_continent * (1.0 - min_continent)
        ocean_ocean_subduction = convergent * (1.0 - max_continent)
        denser_local = smoothstep(-0.05, 0.12, local_density - neighbor_density)

        oceanic = 1.0 - smoothstep(0.08, 0.42, continent_field)
        continental = smoothstep(0.18, 0.76, continent_field)
        shelf = smoothstep(0.12, 0.48, continent_field) * (1.0 - smoothstep(0.52, 1.25, continent_field))
        effective_ocean_age = self._effective_ocean_age(
            local_age,
            oceanic,
            divergent,
            subduction_margin,
            ocean_ocean_subduction,
        )
        old_ocean = smoothstep(0.52, 0.95, effective_ocean_age) * oceanic
        
        # Ruído 'Ridged' (fissurado/escarpado) produz picos afiados e vales em formato de V 
        # característicos de cadeias montanhosas reais, diferente do ruído suave.
        mountain_ridges = 1.0 - np.abs(self.detail_noise * 0.75 + self.base_noise * 0.35)
        folded_noise = 0.45 + 0.85 * mountain_ridges
        subduction_arc_halo = blur_field(subduction_margin * (0.45 + 0.55 * continental), passes=3)
        island_arc_halo = blur_field(ocean_ocean_subduction, passes=2)

        ridge_flank = (self.boundary_type == self.CONTACT_DIVERGENT).astype(float) * np.sqrt(boundary) * oceanic
        ridge_core = divergent**1.18 * oceanic
        fracture_relief = transform**1.25 * oceanic * (0.04 + 0.10 * stress)

        collisional_mountains = (
            continental_collision**0.95
            * (1.20 + 1.45 * stress)
            * (0.55 + 0.75 * continent_field)
            * folded_noise
        )
        subduction_arc = (
            (subduction_margin**1.25 * 0.82 + subduction_arc_halo**1.38 * 0.46)
            * (0.65 + 1.05 * stress)
            * (0.40 + 0.85 * continental)
            * folded_noise
        )
        island_arc = (
            ocean_ocean_subduction**1.70 * 0.13
            + island_arc_halo**1.45 * 0.10
        ) * (0.65 + 1.10 * stress) * (0.65 + 0.35 * oceanic)
        trench_cut = -(
            subduction_margin**1.16 * (0.40 + 0.55 * stress) * (0.55 + 0.45 * denser_local)
            + ocean_ocean_subduction**1.18 * (0.45 + 0.60 * stress)
        ) * oceanic * (0.82 + 0.34 * old_ocean)
        ocean_ridge = ridge_core * (0.42 + 0.42 * stress) + ridge_flank * 0.15
        central_rift = -ridge_core**1.85 * 0.055
        continental_rift = divergent**1.18 * continental
        breakup_core = continental_rift * smoothstep(0.18, 0.76, stress)
        breakup_halo = blur_field(breakup_core, passes=2, center_weight=0.44)
        continental_breakup = np.clip(
            breakup_core * (0.86 + 0.20 * self.coast_warp_noise)
            + breakup_halo * 0.42,
            0.0,
            1.0,
        )
        rift_valley = -continental_rift * (0.08 + 0.12 * stress)
        breakup_seaway = -continental_breakup * (
            0.44
            + 0.34 * stress
            + 0.16 * smoothstep(0.36, 1.18, continent_field)
        )
        rift_shoulders = continental_rift**1.45 * (0.035 + 0.06 * stress) * (1.0 - continental_breakup * 0.68)
        continental_transform = transform**1.60 * continental
        fault_scarp = (
            transform**1.60
            * (0.006 + 0.020 * stress)
            * (0.82 - 0.56 * continental)
            + blur_field(continental_transform, passes=2, center_weight=0.50) * (0.004 + 0.010 * stress)
        )
        abyssal_hills = oceanic * (self.detail_noise * 0.052 + self.base_noise * 0.025)
        abyssal_variation = -0.08 * oceanic * smoothstep(-0.2, 1.0, self.base_noise)
        self._update_persistent_geology(collisional_mountains, subduction_arc, island_arc)
        inherited_mountains = self.orogeny_memory * (0.34 + 0.58 * continental)
        hotspot_volcanism = self.hotspot_field * (0.28 + 0.88 * oceanic + 0.22 * continental)

        raw = (
            -0.78
            - 0.45 * np.sqrt(effective_ocean_age) * oceanic  # Subsidencia termica: raiz da idade da crosta.
            + shelf * 0.18
            + continent_field * (0.46 + 0.20 * local_continentality)
            + self.base_noise * (0.085 + 0.028 * continental)
            + self.detail_noise * (0.030 + 0.024 * continental)
            + abyssal_hills
            + abyssal_variation
            + collisional_mountains
            + inherited_mountains
            + subduction_arc
            + island_arc
            + hotspot_volcanism
            + trench_cut
            + ocean_ridge
            + central_rift
            + rift_valley
            + breakup_seaway
            + rift_shoulders
            + fault_scarp
            + fracture_relief
        )

        # Flutuacao do Nivel do Mar Eustatico:
        # Oceanos jovens sao quentes/expansivos e deslocam agua para os continentes (nivel do mar sobe).
        # Oceanos antigos sao frios/densos e os oceanos ficam profundos (nivel do mar desce).
        current_mean_ocean_age = (
            float(np.mean(effective_ocean_age[oceanic > 0.5])) if np.any(oceanic > 0.5) else 0.5
        )
        
        if self.reference_sea_level is None:
            self.reference_sea_level = float(np.quantile(raw, 0.71))
            self.initial_mean_ocean_age = current_mean_ocean_age
            
        eustatic_fluctuation = (self.initial_mean_ocean_age - current_mean_ocean_age) * 0.65
        sea_level = self.reference_sea_level + self.sea_level_offset + eustatic_fluctuation
        elevation = raw - sea_level

        # Regra geologica: interiores continentais podem ser altos, mas
        # cordilheiras realmente altas exigem orogenia: colisao continental
        # ou arco de subduccao. Transformantes e ruido continental nao devem
        # criar montanhas extensas por si so.
        orogenic_signal = np.clip(collisional_mountains + subduction_arc + island_arc + self.orogeny_memory, 0.0, 2.0)
        interior_limit = 0.72 + 0.16 * smoothstep(0.35, 1.20, continent_field)
        hotspot_limit = np.clip(self.hotspot_field * 1.6, 0.0, 0.80)
        rift_limit = interior_limit + np.clip(rift_shoulders * 2.2, 0.0, 0.22)
        mountain_limit = np.where(orogenic_signal > 0.06, 2.15, rift_limit + hotspot_limit)
        elevation = np.minimum(elevation, mountain_limit)
        breakup_channel = smoothstep(0.24, 0.62, continental_breakup)
        channel_floor = -0.035 - breakup_channel * (0.12 + 0.10 * stress)
        elevation = np.where(breakup_channel > 0.02, np.minimum(elevation, channel_floor), elevation)
        elevation = self._apply_surface_processes(elevation, shelf, orogenic_signal)
        self.elevation = np.clip(elevation, -1.35, 2.15)
        gy, gx = np.gradient(self.elevation)
        self.slope = np.clip(np.sqrt(gx * gx + gy * gy) * 9.0, 0.0, 1.0)

    def _continent_field(self) -> np.ndarray:
        if not self.cratons:
            return np.zeros((self.height, self.width), dtype=float)

        centers = np.array([c.center for c in self.cratons], dtype=np.float32)  # (C, 3)
        radii = np.array([c.radius for c in self.cratons], dtype=np.float32)
        heights = np.array([c.height for c in self.cratons], dtype=np.float32)
        shelves = np.array([c.shelf for c in self.cratons], dtype=np.float32)
        elongations = np.array([c.elongation for c in self.cratons], dtype=np.float32)
        orientations = np.array([c.orientation for c in self.cratons], dtype=np.float32)
        lobe_phases = np.array([c.lobe_phase for c in self.cratons], dtype=np.float32)
        edge_roughness = np.array([c.edge_roughness for c in self.cratons], dtype=np.float32)
        craton_plate_ids = np.array([c.plate_id for c in self.cratons], dtype=np.int16)

        xyz_f32 = self.xyz_flat_f32
        cos_all = xyz_f32 @ centers.T
        field = np.zeros(self.height * self.width, dtype=np.float32)
        flat_plate_ids = self.plate_ids.ravel()
        flat_boundary = self.boundary_strength.ravel().astype(np.float32)
        flat_boundary_type = self.boundary_type.ravel()
        flat_stress = np.clip(self.boundary_stress.ravel().astype(np.float32) * np.float32(150.0), 0.0, 1.0)
        flat_warp = self.coast_warp_noise.ravel().astype(np.float32)
        flat_detail = self.coast_detail_noise.ravel().astype(np.float32)
        ref_z = np.array([0.0, 0.0, 1.0], dtype=np.float32)
        ref_y = np.array([0.0, 1.0, 0.0], dtype=np.float32)

        for i in range(len(self.cratons)):
            axis_stretch = max(float(elongations[i]), 1.0 / max(float(elongations[i]), 0.2))
            reach = float(radii[i]) * 2.18 * min(axis_stretch, 1.85)
            cutoff = np.cos(np.float32(min(reach * 2.6, np.pi)))
            mask = cos_all[:, i] > cutoff
            if not mask.any():
                continue
                
            same_plate_mask = (flat_plate_ids[mask] == craton_plate_ids[i])

            center = centers[i]
            reference = ref_y if abs(float(np.dot(center, ref_z))) > 0.86 else ref_z
            east = normalize(np.cross(reference, center)).astype(np.float32)
            north = normalize(np.cross(center, east)).astype(np.float32)
            rotation = orientations[i]
            local_x_axis = east * np.cos(rotation) + north * np.sin(rotation)
            local_y_axis = -east * np.sin(rotation) + north * np.cos(rotation)

            local_xyz = xyz_f32[mask]
            cos_a = np.clip(cos_all[mask, i], np.float32(-1.0), np.float32(1.0))
            chord = np.sqrt(np.float32(2.0) * (np.float32(1.0) - cos_a))
            x = local_xyz @ local_x_axis
            y = local_xyz @ local_y_axis
            theta = np.arctan2(y, x)

            elongation = max(float(elongations[i]), 0.35)
            x_scale = np.float32(max(elongation, 0.42))
            y_scale = np.float32(max(1.0 / elongation, 0.42))
            elliptical_chord = np.sqrt((x / x_scale) ** 2 + (y / y_scale) ** 2)

            lobes = (
                np.float32(0.44) * np.sin(theta * np.float32(3.0) + lobe_phases[i])
                + np.float32(0.30) * np.sin(theta * np.float32(5.0) - lobe_phases[i] * np.float32(0.7))
                + np.float32(0.18) * np.sin(theta * np.float32(8.0) + lobe_phases[i] * np.float32(1.9))
            )
            local_noise = flat_warp[mask] * np.float32(0.38) + flat_detail[mask] * np.float32(0.22)
            edge_multiplier = np.clip(
                np.float32(1.0) + edge_roughness[i] * (lobes + local_noise),
                np.float32(0.56),
                np.float32(1.68),
            )
            organic_chord = np.maximum(elliptical_chord / edge_multiplier, chord * np.float32(0.42))

            r = radii[i]
            core = np.exp(-((organic_chord / r) ** np.float32(2.35)))
            shelf = np.exp(-((organic_chord / (r * np.float32(1.96))) ** np.float32(3.55))) * shelves[i]
            coast_band = smoothstep(float(r * 0.72), float(r * 1.88), organic_chord) * (
                1.0 - smoothstep(float(r * 1.88), float(r * 2.65), organic_chord)
            )
            
            field_addition = heights[i] * core + shelf
            field_addition += shelves[i] * np.float32(0.15) * coast_band * local_noise

            # Fronteiras de placas nao devem riscar um continente por baixo.
            # So reduzimos o craton quando a borda e divergente e ativa o
            # bastante para abrir uma ruptura real.
            divergent_breakup = (
                (flat_boundary_type[mask] == self.CONTACT_DIVERGENT).astype(np.float32)
                * smoothstep(0.18, 0.84, flat_boundary[mask])
                * smoothstep(0.16, 0.72, flat_stress[mask])
            )
            cross_plate_factor = np.clip(
                np.float32(0.99) - divergent_breakup * np.float32(0.81),
                np.float32(0.18),
                np.float32(1.00),
            )
            field_addition = np.where(same_plate_mask, field_addition, field_addition * cross_plate_factor)
            
            field[mask] += field_addition

        field = field.reshape(self.height, self.width).astype(float)
        field *= 0.90 + 0.10 * self.base_noise + 0.045 * self.coast_warp_noise

        coastal_band = smoothstep(0.08, 0.42, field) * (1.0 - smoothstep(0.54, 1.18, field))
        coastal_texture = self.coast_warp_noise * 0.50 + self.coast_detail_noise * 0.42
        bay_cut = smoothstep(0.58, 1.46, -coastal_texture) * coastal_band
        peninsula_push = smoothstep(0.66, 1.58, coastal_texture) * coastal_band
        field += peninsula_push * 0.10
        field -= bay_cut * 0.115

        near_land = blur_field(smoothstep(0.20, 0.58, field), passes=4, center_weight=0.50)
        shelf_zone = smoothstep(0.08, 0.46, near_land) * (1.0 - smoothstep(0.44, 0.92, field))
        island_seed = smoothstep(
            1.02,
            1.78,
            self.archipelago_noise + self.coast_detail_noise * 0.25,
        )
        field += island_seed * shelf_zone * 0.17
        return np.clip(field, 0.0, 2.4)

    def _build_ice_fields(
        self,
        elevation: np.ndarray,
        land: np.ndarray,
        ocean: np.ndarray,
        snow_amount: np.ndarray,
        depth: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        land_f = land.astype(float)
        ocean_f = ocean.astype(float)
        latitude_ice = smoothstep(54.0, 82.0, np.abs(self.lat_degrees))
        thermal_ice = smoothstep(0.50, 0.92, 1.0 - self.temperature)
        cold = np.clip(latitude_ice * 0.55 + thermal_ice * 0.70, 0.0, 1.0)

        near_ocean = blur_field(ocean_f, passes=3, center_weight=0.50)
        near_land = blur_field(land_f, passes=8, center_weight=0.50)
        shallow_water = 1.0 - smoothstep(0.10, 0.82, depth)
        regional_noise = np.clip(
            0.58
            + self.coast_warp_noise * 0.12
            + self.coast_detail_noise * 0.08
            + self.base_noise * 0.06,
            0.32,
            0.92,
        )

        coastal_snow = (
            land_f
            * near_ocean
            * smoothstep(0.48, 0.82, cold)
            * smoothstep(0.16, 0.68, self.precipitation)
            * regional_noise
        )
        land_ice = np.maximum(snow_amount * land_f, coastal_snow)
        glacial_source = blur_field(land_ice, passes=8, center_weight=0.46)

        ice_shelf = (
            ocean_f
            * smoothstep(0.045, 0.42, glacial_source)
            * smoothstep(0.42, 0.82, cold)
            * (0.34 + shallow_water * 0.66)
            * (0.55 + near_land * 0.70)
        )
        pack_ice = (
            ocean_f
            * smoothstep(63.0, 84.0, np.abs(self.lat_degrees))
            * smoothstep(0.50, 0.90, cold)
            * (0.24 + near_land * 0.50 + shallow_water * 0.25)
            * regional_noise
        )
        fracture_noise = smoothstep(
            1.12,
            1.86,
            self.archipelago_noise + self.coast_detail_noise * 0.28,
        )
        sea_ice = np.maximum(ice_shelf, pack_ice)
        sea_ice = np.clip(sea_ice * (1.20 + near_land * 0.82), 0.0, 1.0)
        sea_ice = np.clip(sea_ice - fracture_noise * sea_ice * 0.22, 0.0, 1.0)
        sea_ice *= 1.0 - np.clip(self.hotspot_field * 0.22 + self.active_volcanism * 0.18, 0.0, 0.35)

        self.land_ice = np.clip(land_ice, 0.0, 1.0)
        self.sea_ice = np.clip(sea_ice, 0.0, 1.0)
        return self.land_ice, self.sea_ice

    def _render_base_rgb(self) -> np.ndarray:
        elevation = self.elevation
        rgb = np.zeros((self.height, self.width, 3), dtype=float)

        ocean = elevation <= 0.0
        land = ~ocean

        non_ridge_boundary = (
            self.boundary_strength
            * (self.boundary_type != self.CONTACT_DIVERGENT).astype(float)
            * ocean
        )
        visual_bathymetry = elevation + non_ridge_boundary * 0.22
        depth = np.clip(-visual_bathymetry, 0.0, 1.25) / 1.25
        shallow = np.array([0.20, 0.58, 0.68])
        mid_ocean = np.array([0.04, 0.30, 0.52])
        deep_ocean = np.array([0.015, 0.07, 0.22])
        ridge_water = np.array([0.32, 0.73, 0.76])
        ocean_rgb = mix(shallow, mid_ocean, smoothstep(0.02, 0.45, depth))
        ocean_rgb = ocean_rgb * (1.0 - smoothstep(0.50, 1.0, depth))[..., None] + mix(
            mid_ocean, deep_ocean, smoothstep(0.50, 1.0, depth)
        ) * smoothstep(0.50, 1.0, depth)[..., None]
        old_ocean_tint = smoothstep(0.55, 0.98, self.seafloor_age) * ocean
        ocean_rgb = ocean_rgb * (1.0 - old_ocean_tint[..., None] * 0.18) + np.array([0.02, 0.10, 0.25]) * (
            old_ocean_tint[..., None] * 0.18
        )
        ridge_visible = (
            (self.boundary_type == self.CONTACT_DIVERGENT).astype(float)
            * np.sqrt(self.boundary_strength)
            * smoothstep(0.08, 0.92, -self.elevation)
            * 0.55
        )
        ocean_rgb = ocean_rgb * (1.0 - ridge_visible[..., None] * 0.24) + ridge_water * (
            ridge_visible[..., None] * 0.24
        )
        sediment_plume = self.delta_field * ocean
        ocean_rgb = ocean_rgb * (1.0 - sediment_plume[..., None] * 0.30) + np.array([0.43, 0.63, 0.54]) * (
            sediment_plume[..., None] * 0.30
        )
        rgb[ocean] = ocean_rgb[ocean]

        height = np.clip(elevation, 0.0, 1.75) / 1.75
        moisture = np.clip(self.precipitation * 0.86 + self.moisture_noise * 0.075, 0.0, 1.0)
        temperature = np.clip(self.temperature, 0.0, 1.0)
        desert_belt = np.exp(-((np.abs(self.lat_degrees) - 27.0) / 13.0) ** 2)
        desert_factor = np.clip(desert_belt * (1.0 - moisture) * (0.75 + temperature * 0.85), 0.0, 1.0)
        tundra_factor = np.clip((1.0 - temperature) * smoothstep(0.08, 0.55, height), 0.0, 1.0)

        wet_green = np.array([0.12, 0.42, 0.18])
        grass = np.array([0.38, 0.56, 0.24])
        dry = np.array([0.70, 0.62, 0.36])
        tundra = np.array([0.53, 0.58, 0.48])
        rock = np.array([0.46, 0.40, 0.33])
        snow = np.array([0.92, 0.94, 0.92])
        beach = np.array([0.82, 0.76, 0.55])

        low_land = mix(grass, wet_green, moisture)
        low_land = low_land * (1.0 - desert_factor[..., None]) + dry * desert_factor[..., None]
        low_land = low_land * (1.0 - tundra_factor[..., None] * 0.72) + tundra * (tundra_factor[..., None] * 0.72)
        high_land = mix(low_land, rock, smoothstep(0.22, 0.72, height))
        
        # Neve agora desce até o nível do mar (0.0) nos polos (90 graus)
        snow_line = 0.76 - np.clip(np.abs(self.lat_degrees) / 95.0, 0.0, 0.76)
        snow_amount = smoothstep(snow_line, snow_line + 0.15, height)
        land_ice, sea_ice = self._build_ice_fields(elevation, land, ocean, snow_amount, depth)
        snow_amount = np.maximum(snow_amount, land_ice)
        land_rgb = high_land * (1.0 - snow_amount[..., None]) + snow * snow_amount[..., None]

        beach_texture = np.clip(0.82 + self.coast_detail_noise * 0.055 + self.coast_warp_noise * 0.035, 0.62, 1.08)
        beach_amount = (1.0 - smoothstep(0.0, 0.055, elevation)) * beach_texture
        land_rgb = land_rgb * (1.0 - beach_amount[..., None]) + beach * beach_amount[..., None]
        river_color = np.array([0.10, 0.42, 0.58])
        river_visible = self.river_mask * (1.0 - snow_amount * 0.72)
        land_rgb = land_rgb * (1.0 - river_visible[..., None] * 0.56) + river_color * (
            river_visible[..., None] * 0.56
        )
        delta_green = np.array([0.42, 0.58, 0.34])
        land_rgb = land_rgb * (1.0 - self.delta_field[..., None] * 0.20) + delta_green * (
            self.delta_field[..., None] * 0.20
        )
        rgb[land] = land_rgb[land]

        compact_ice = smoothstep(0.30, 0.86, sea_ice)
        sea_ice_color = mix(np.array([0.84, 0.93, 0.96]), np.array([0.96, 0.98, 0.96]), compact_ice)
        lead_texture = smoothstep(
            1.18,
            1.92,
            self.coast_detail_noise + self.archipelago_noise * 0.34,
        )
        ice_alpha = np.clip(smoothstep(0.055, 0.62, sea_ice) * 0.78 - lead_texture * sea_ice * 0.18, 0.0, 0.86)
        rgb = rgb * (1.0 - ice_alpha[..., None]) + sea_ice_color * ice_alpha[..., None]
        ice_edge = sea_ice * (1.0 - smoothstep(0.34, 0.84, sea_ice)) * ocean
        rgb = rgb * (1.0 - ice_edge[..., None] * 0.16) + np.array([0.82, 0.94, 0.96]) * (
            ice_edge[..., None] * 0.16
        )

        lava = np.array([0.76, 0.28, 0.15])  # Vermelho/Laranja vulcânico brilhante
        hotspot_visible = np.clip(self.hotspot_field * smoothstep(-0.08, 0.20, elevation), 0.0, 0.85)
        arc_visible = np.clip(self.active_volcanism * smoothstep(0.05, 0.65, elevation), 0.0, 0.75)
        total_volcanism = np.clip(hotspot_visible + arc_visible, 0.0, 1.0)
        rgb = rgb * (1.0 - total_volcanism[..., None] * 0.65) + lava * (total_volcanism[..., None] * 0.65)

        gy, gx = np.gradient(elevation)
        normals = np.dstack([-gx * 14.0, -gy * 14.0, np.ones_like(elevation)])
        normals = normalize(normals, axis=2)
        light = normalize(np.array([-0.48, 0.34, 0.81]))
        hillshade = np.clip(0.82 + np.sum(normals * light, axis=2) * 0.28, 0.70, 1.16)
        hillshade = np.where(ocean, 0.99 + (hillshade - 1.0) * 0.22, hillshade)
        ocean_relief_light = np.where(ocean, self.slope * 0.055 + ridge_visible * 0.045, 0.0)
        shade = np.clip(
            0.98
            + self.detail_noise * 0.035
            + self.base_noise * 0.025
            - self.slope * 0.075
            + ocean_relief_light,
            0.82,
            1.16,
        )
        rgb *= (shade * hillshade)[..., None]
        return np.clip(rgb, 0.0, 1.0)

    def display_rgb(
        self,
        show_boundaries: bool,
        show_plate_tint: bool,
        view_mode: str = "natural",
    ) -> np.ndarray:
        if view_mode == "elevation":
            rgb = self.elevation_grayscale_rgb()
        elif view_mode == "plates":
            rgb = self.plates_rgb(show_boundaries=False)
        else:
            rgb = self.base_rgb.copy()

        if show_plate_tint:
            plate_rgb = self.plate_palette[self.plate_ids]
            rgb = rgb * 0.88 + plate_rgb * 0.12

        if show_boundaries:
            rgb = self._overlay_boundaries(rgb)

        return np.clip(rgb, 0.0, 1.0)

    def elevation_grayscale_rgb(self) -> np.ndarray:
        low = float(np.quantile(self.elevation, 0.01))
        high = float(np.quantile(self.elevation, 0.995))
        normalized = np.clip((self.elevation - low) / max(high - low, 1e-12), 0.0, 1.0)
        sea_mask = self.elevation <= 0.0
        normalized = np.where(sea_mask, normalized * 0.48, 0.46 + normalized * 0.54)
        shaded = np.clip(normalized * (1.04 - self.slope * 0.23), 0.0, 1.0)
        return np.repeat(shaded[..., None], 3, axis=2)

    def plates_rgb(self, show_boundaries: bool = True) -> np.ndarray:
        rgb = self.plate_palette[self.plate_ids].copy()
        rgb = rgb * (0.88 + self.base_noise[..., None] * 0.025)
        if show_boundaries:
            rgb = self._overlay_boundaries(rgb, exact_alpha=0.92, soft_alpha=0.45)
        return np.clip(rgb, 0.0, 1.0)

    def _overlay_boundaries(
        self,
        rgb: np.ndarray,
        exact_alpha: float = 0.72,
        soft_alpha: float = 0.58,
    ) -> np.ndarray:
        alpha = np.clip(self.boundary_strength * soft_alpha, 0.0, 0.64)
        alpha = np.where(self.boundary_strength > 0.24, alpha, 0.0)
        alpha = np.maximum(alpha, self.boundary_exact.astype(float) * exact_alpha)

        color_map = np.zeros_like(rgb)
        for contact_type, color in self.CONTACT_COLORS.items():
            color_map[self.boundary_type == contact_type] = color
        return rgb * (1.0 - alpha[..., None]) + color_map * alpha[..., None]

    def _make_plate_palette(self) -> np.ndarray:
        hues = np.linspace(0.0, 1.0, len(self.plates), endpoint=False)
        palette_rng = np.random.default_rng(self.seed + 991)
        palette_rng.shuffle(hues)
        palette = []
        for hue in hues:
            angle = 2.0 * np.pi * hue
            color = np.array(
                [
                    0.52 + 0.36 * np.cos(angle),
                    0.54 + 0.30 * np.cos(angle - 2.0),
                    0.56 + 0.32 * np.cos(angle + 2.0),
                ]
            )
            palette.append(np.clip(color, 0.18, 0.9))
        return np.asarray(palette)

    def _make_stats(self) -> dict:
        exact = self.boundary_exact
        total_boundary = max(int(exact.sum()), 1)
        land_fraction = float(np.mean(self.elevation > 0.0))
        plate_cells = np.bincount(self.plate_ids.ravel(), minlength=len(self.plates)).astype(float)
        plate_area = plate_cells / max(float(plate_cells.sum()), 1.0)
        return {
            "land_fraction": land_fraction,
            "mean_elevation": float(np.mean(self.elevation)),
            "max_elevation": float(np.max(self.elevation)),
            "min_elevation": float(np.min(self.elevation)),
            "convergent": int(np.sum(exact & (self.boundary_type == self.CONTACT_CONVERGENT))),
            "transform": int(np.sum(exact & (self.boundary_type == self.CONTACT_TRANSFORM))),
            "divergent": int(np.sum(exact & (self.boundary_type == self.CONTACT_DIVERGENT))),
            "total_boundary": total_boundary,
            "mean_stress": float(np.mean(self.boundary_stress[exact])) if exact.any() else 0.0,
            "largest_plate": float(np.max(plate_area)),
            "smallest_plate": float(np.min(plate_area)),
            "median_plate": float(np.median(plate_area)),
            "mean_slope": float(np.mean(self.slope)),
            "hotspots": len(self.hotspots),
            "hotspot_activity": float(np.max(self.hotspot_field)) if self.hotspot_field.size else 0.0,
            "orogeny_memory": float(np.max(self.orogeny_memory)) if self.orogeny_memory.size else 0.0,
            "mean_precipitation": float(np.mean(self.precipitation)) if self.precipitation.size else 0.0,
            "river_activity": float(np.mean(self.river_mask > 0.18)) if self.river_mask.size else 0.0,
            "mean_ocean_age": (
                float(np.mean(self.seafloor_age[self.elevation <= 0.0]))
                if np.any(self.elevation <= 0.0)
                else 0.0
            ),
            "mean_erosion": float(np.mean(self.erosion_field)) if self.erosion_field.size else 0.0,
            "land_ice_fraction": float(np.mean(self.land_ice > 0.35)) if self.land_ice.size else 0.0,
            "sea_ice_fraction": float(np.mean(self.sea_ice > 0.20)) if self.sea_ice.size else 0.0,
            "last_event": self.tectonic_events[-1] if self.tectonic_events else "nenhum rearranjo",
        }

    def plate_lon_lat(self, plate: Plate) -> tuple[float, float]:
        lon = np.degrees(np.arctan2(plate.seed[1], plate.seed[0]))
        lat = np.degrees(np.arcsin(np.clip(plate.seed[2], -1.0, 1.0)))
        return float(lon), float(lat)

    def plate_future_lon_lat(self, plate: Plate, scale: float = 85.0) -> tuple[float, float]:
        future = normalize(rotate_vector(plate.seed, plate.euler_axis, plate.speed * scale))
        lon = np.degrees(np.arctan2(future[1], future[0]))
        lat = np.degrees(np.arcsin(np.clip(future[2], -1.0, 1.0)))
        return float(lon), float(lat)


class TectonicPlanetApp:
    """Interface grafica com mapa 2:1, globo 3D e exportacao PNG."""

    def __init__(self, config: AppConfig = AppConfig()):
        self.config = config
        self.seed_rng = np.random.default_rng(config.seed)
        self.current_seed = config.seed
        self.running = True
        self.show_boundaries = False
        self.show_vectors = False
        self.show_plate_tint = False
        self.view_mode = "natural"
        self.resolution_index = default_resolution_index(config.map_width, config.map_height)
        self.globe_azimuth = -48.0
        self.status_message = "Pronto"
        self._redraw_count = 0

        self.model = self._new_model(config.num_plates, self.current_seed)
        self.current_rgb = self.model.display_rgb(self.show_boundaries, self.show_plate_tint, self.view_mode)

        self.fig = plt.figure(figsize=(16, 9), facecolor="#f4f6f5")
        self._set_window_title("Planeta tectonico")
        self._build_layout()
        self._build_controls()
        self._connect_events()

        self._redraw()
        self.animation = FuncAnimation(
            self.fig,
            self._animate,
            interval=self.config.interval_ms,
            blit=False,
            cache_frame_data=False,
        )

    def _new_model(self, num_plates: int, seed: int) -> PlanetTectonics:
        sea_level = getattr(self, "sea_level_slider", None)
        offset = 0.0 if sea_level is None else float(sea_level.val)
        _name, width, height = RESOLUTION_LEVELS[self.resolution_index]
        return PlanetTectonics(
            width=width,
            height=height,
            num_plates=num_plates,
            seed=seed,
            dt_myr=self.config.dt_myr,
            sea_level_offset=offset,
        )

    def _build_layout(self) -> None:
        grid = self.fig.add_gridspec(
            nrows=9,
            ncols=14,
            left=0.04,
            right=0.98,
            bottom=0.17,
            top=0.92,
            wspace=0.72,
            hspace=0.72,
        )
        self.ax_map = self.fig.add_subplot(grid[:, :9])
        self.ax_info = self.fig.add_subplot(grid[:, 9:])
        self.globe_fig = plt.figure(figsize=(6.6, 6.2), facecolor="#071016")
        self.ax_globe = self.globe_fig.add_subplot(111, projection="3d")
        self._set_window_title("Globo 3D do planeta", self.globe_fig)
        self.globe_visible = True
        self.globe_fig.canvas.mpl_connect("close_event", lambda _event: setattr(self, "globe_visible", False))

        self.fig.suptitle(
            "Simulacao global de placas tectonicas",
            fontsize=17,
            fontweight="bold",
            color="#14213d",
        )

    def _build_controls(self) -> None:
        self.pause_button = self._make_button([0.04, 0.065, 0.085, 0.045], "Pausar")
        self.new_button = self._make_button([0.135, 0.065, 0.085, 0.045], "Novo")
        self.reset_button = self._make_button([0.23, 0.065, 0.085, 0.045], "Reset")
        self.save_button = self._make_button([0.325, 0.065, 0.105, 0.045], "Salvar 2:1")
        self.elevation_save_button = self._make_button([0.44, 0.065, 0.105, 0.045], "Salvar elev.")
        self.plates_save_button = self._make_button([0.555, 0.065, 0.105, 0.045], "Salvar placas")
        self.boundary_button = self._make_button([0.04, 0.02, 0.105, 0.035], "Fronteiras")
        self.vector_button = self._make_button([0.155, 0.02, 0.085, 0.035], "Vetores")
        self.tint_button = self._make_button([0.25, 0.02, 0.095, 0.035], "Placas")
        self.view_button = self._make_button([0.355, 0.02, 0.115, 0.035], "Elevacao")

        self.speed_slider = Slider(
            ax=self.fig.add_axes([0.79, 0.105, 0.17, 0.026]),
            label="passos/frame",
            valmin=1,
            valmax=20,
            valinit=2,
            valstep=1,
            color="#2a9d8f",
        )
        self.plates_slider = Slider(
            ax=self.fig.add_axes([0.79, 0.066, 0.17, 0.026]),
            label="placas",
            valmin=12,
            valmax=24,
            valinit=self.config.num_plates,
            valstep=1,
            color="#457b9d",
        )
        self.sea_level_slider = Slider(
            ax=self.fig.add_axes([0.79, 0.027, 0.17, 0.026]),
            label="nivel do mar",
            valmin=SEA_LEVEL_MIN,
            valmax=SEA_LEVEL_MAX,
            valinit=0.0,
            valstep=0.01,
            color="#e76f51",
        )
        self.resolution_slider = Slider(
            ax=self.fig.add_axes([0.50, 0.027, 0.17, 0.026]),
            label="resolucao",
            valmin=0,
            valmax=len(RESOLUTION_LEVELS) - 1,
            valinit=self.resolution_index,
            valstep=1,
            color="#6a994e",
        )

    def _make_button(self, rect: Iterable[float], label: str) -> Button:
        axis = self.fig.add_axes(rect)
        button = Button(axis, label, color="#ffffff", hovercolor="#dfe7e3")
        button.label.set_fontsize(9.5)
        button.label.set_color("#14213d")
        return button

    def _connect_events(self) -> None:
        self.pause_button.on_clicked(lambda _event: self.toggle_running())
        self.new_button.on_clicked(lambda _event: self.restart(random_seed=True))
        self.reset_button.on_clicked(lambda _event: self.restart(random_seed=False))
        self.save_button.on_clicked(lambda _event: self.save_map())
        self.elevation_save_button.on_clicked(lambda _event: self.save_elevation_map())
        self.plates_save_button.on_clicked(lambda _event: self.save_plates_map())
        self.boundary_button.on_clicked(lambda _event: self.toggle_boundaries())
        self.vector_button.on_clicked(lambda _event: self.toggle_vectors())
        self.tint_button.on_clicked(lambda _event: self.toggle_plate_tint())
        self.view_button.on_clicked(lambda _event: self.toggle_elevation_view())
        self.plates_slider.on_changed(self._on_plate_count_changed)
        self.sea_level_slider.on_changed(self._on_sea_level_changed)
        self.resolution_slider.on_changed(self._on_resolution_changed)
        self.fig.canvas.mpl_connect("key_press_event", self._on_key_press)

    def _set_window_title(self, title: str, fig=None) -> None:
        target_fig = self.fig if fig is None else fig
        manager = getattr(target_fig.canvas, "manager", None)
        if manager is not None:
            try:
                manager.set_window_title(title)
            except Exception:
                pass

    def _animate(self, _frame: int) -> list:
        if self.running:
            steps = int(self.speed_slider.val)
            self.model.step(steps)
            self.globe_azimuth = (self.globe_azimuth + 0.65 * steps) % 360.0
        self._redraw()
        return []

    def _redraw(self) -> None:
        self.current_rgb = self.model.display_rgb(
            self.show_boundaries,
            self.show_plate_tint,
            self.view_mode,
        )
        self._draw_map()
        if self._redraw_count % 6 == 0:
            self._draw_globe()
        if self._redraw_count % 3 == 0:
            self._draw_info()
        self._redraw_count += 1
        self.fig.canvas.draw_idle()

    def _draw_map(self) -> None:
        ax = self.ax_map
        if not hasattr(self, '_map_image') or self._map_image is None:
            ax.clear()
            self._map_image = ax.imshow(
                self.current_rgb,
                origin="lower",
                extent=[-180, 180, -90, 90],
                interpolation="bilinear",
                aspect="auto",
            )
            ax.set_title("Projecao equiretangular 2:1", fontsize=12, fontweight="bold")
            ax.set_xlabel("longitude")
            ax.set_ylabel("latitude")
            ax.set_xlim(-180, 180)
            ax.set_ylim(-90, 90)
            ax.set_xticks(np.arange(-180, 181, 60))
            ax.set_yticks(np.arange(-90, 91, 30))
            ax.grid(color="#ffffff", alpha=0.26, linewidth=0.8)
            self._vector_artists = []
        else:
            self._map_image.set_data(self.current_rgb)
            # Limpar somente vetores antigos
            for artist in self._vector_artists:
                artist.remove()
            self._vector_artists = []

        if self.show_vectors:
            self._draw_plate_vectors(ax)

    def _draw_plate_vectors(self, ax) -> None:
        for plate in self.model.plates:
            lon, lat = self.model.plate_lon_lat(plate)
            future_lon, future_lat = self.model.plate_future_lon_lat(plate)
            delta_lon = future_lon - lon
            if delta_lon > 180.0:
                future_lon -= 360.0
            elif delta_lon < -180.0:
                future_lon += 360.0

            if abs(future_lon - lon) > 95.0:
                continue

            dot = ax.plot(lon, lat, "o", markersize=3.8, color="#111111", markeredgecolor="white", zorder=8)
            self._vector_artists.extend(dot)
            ann = ax.annotate(
                "",
                xy=(future_lon, future_lat),
                xytext=(lon, lat),
                arrowprops={
                    "arrowstyle": "->",
                    "color": "#111111",
                    "lw": 1.2,
                    "alpha": 0.78,
                },
                zorder=9,
            )
            self._vector_artists.append(ann)
            txt = ax.text(
                lon + 2.0,
                lat + 2.0,
                str(plate.plate_id),
                fontsize=7.5,
                color="#111111",
                bbox={
                    "boxstyle": "round,pad=0.12",
                    "facecolor": "white",
                    "edgecolor": "none",
                    "alpha": 0.68,
                },
                zorder=10,
            )
            self._vector_artists.append(txt)

    def _draw_globe(self) -> None:
        if not getattr(self, "globe_visible", True):
            return

        ax = self.ax_globe
        ax.clear()
        stride = self.config.globe_stride
        lat = self.model.lat[::stride]
        lon = self.model.lon[::stride]
        lon_grid, lat_grid = np.meshgrid(lon, lat)
        radius = 1.0 + np.clip(self.model.elevation[::stride, ::stride], -1.0, 1.7) * 0.035
        rgb = self.current_rgb[::stride, ::stride, :]

        lon_grid = np.concatenate([lon_grid, lon_grid[:, :1] + 2.0 * np.pi], axis=1)
        lat_grid = np.concatenate([lat_grid, lat_grid[:, :1]], axis=1)
        radius = np.concatenate([radius, radius[:, :1]], axis=1)
        rgb = np.concatenate([rgb, rgb[:, :1, :]], axis=1)

        x = radius * np.cos(lat_grid) * np.cos(lon_grid)
        y = radius * np.cos(lat_grid) * np.sin(lon_grid)
        z = radius * np.sin(lat_grid)

        ax.plot_surface(
            x,
            y,
            z,
            rstride=1,
            cstride=1,
            facecolors=rgb,
            linewidth=0,
            antialiased=False,
            shade=False,
        )
        ax.set_axis_off()
        ax.set_box_aspect([1, 1, 1])
        ax.view_init(elev=19.0, azim=self.globe_azimuth)
        ax.set_title("Globo 3D da mesma textura", fontsize=12, fontweight="bold", pad=8)
        limit = 1.08
        ax.set_xlim(-limit, limit)
        ax.set_ylim(-limit, limit)
        ax.set_zlim(-limit, limit)
        self.globe_fig.canvas.draw_idle()

    def _draw_info(self) -> None:
        ax = self.ax_info
        ax.clear()
        ax.axis("off")
        stats = self.model.stats
        total_boundary = max(stats["total_boundary"], 1)
        state = "rodando" if self.running else "pausado"
        land = stats["land_fraction"] * 100.0
        ocean = 100.0 - land

        info = (
            f"Estado: {state}\n"
            f"Semente: {self.current_seed}\n"
            f"Tempo geologico: {self.model.time_myr:.1f} Ma\n"
            f"Resolucao: {self.model.width}x{self.model.height}\n"
            f"Placas: {self.model.num_plates} | mapa: {self.view_mode}\n"
            f"Maior/mediana/menor: "
            f"{stats['largest_plate'] * 100:.1f}% / {stats['median_plate'] * 100:.1f}% / "
            f"{stats['smallest_plate'] * 100:.1f}%\n"
            f"Terra emersa: {land:.1f}% | Oceanos: {ocean:.1f}%\n"
            f"Elevacao relativa: {stats['min_elevation']:.2f} a {stats['max_elevation']:.2f}\n"
            f"Declividade media: {stats['mean_slope']:.3f}\n"
            f"Chuva media: {stats['mean_precipitation']:.2f} | rios: {stats['river_activity'] * 100:.1f}%\n"
            f"Gelo terra/mar: {stats['land_ice_fraction'] * 100:.1f}% / {stats['sea_ice_fraction'] * 100:.1f}%\n"
            f"Idade media do assoalho oceanico: {stats['mean_ocean_age'] * 240:.0f} Ma\n"
            f"Hotspots: {stats['hotspots']} | atividade: {stats['hotspot_activity']:.2f}\n"
            f"Memoria orogenica: {stats['orogeny_memory']:.2f} | erosao: {stats['mean_erosion']:.3f}\n"
            f"Tensao media: {stats['mean_stress']:.4f}\n"
            f"Evento tectonico: {stats['last_event']}\n"
            f"Fronteiras convergentes: {stats['convergent'] / total_boundary * 100:5.1f}%\n"
            f"Fronteiras transformantes: {stats['transform'] / total_boundary * 100:5.1f}%\n"
            f"Fronteiras divergentes: {stats['divergent'] / total_boundary * 100:5.1f}%\n"
            f"Status: {self.status_message}\n\n"
            "Cores das fronteiras:\n"
            "vermelho = colisao/montanhas/fossas\n"
            "amarelo  = falha transformante\n"
            "verde    = dorsal/rifte\n\n"
            "Teclas: espaco, N, R, M, B, V, G, P, E, T"
        )

        ax.text(
            0.02,
            0.98,
            info,
            transform=ax.transAxes,
            va="top",
            ha="left",
            fontsize=9.2,
            family="monospace",
            color="#111111",
            bbox={
                "boxstyle": "round,pad=0.45",
                "facecolor": "#ffffff",
                "edgecolor": "#c8d0cc",
                "alpha": 0.96,
            },
        )

    def save_map(self) -> Path:
        export = np.flipud(np.clip(self.current_rgb, 0.0, 1.0))
        filename = (
            f"mapa_tectonico_2x1_seed{self.current_seed}_"
            f"{int(round(self.model.time_myr)):05d}Ma.png"
        )
        path = Path.cwd() / filename
        plt.imsave(path, export)
        self.status_message = f"Salvo: {filename}"
        print(f"Mapa 2:1 salvo em: {path}")
        self._redraw()
        return path

    def save_elevation_map(self) -> Path:
        rgb = self.model.elevation_grayscale_rgb()
        path = self._save_rgb(rgb, "elevacao_grayscale")
        self.status_message = f"Salvo elevacao: {path.name}"
        self._redraw()
        return path

    def save_plates_map(self) -> Path:
        rgb = self.model.plates_rgb(show_boundaries=True)
        path = self._save_rgb(rgb, "placas_tectonicas")
        self.status_message = f"Salvo placas: {path.name}"
        self._redraw()
        return path

    def _save_rgb(self, rgb: np.ndarray, prefix: str) -> Path:
        filename = f"{prefix}_seed{self.current_seed}_{int(round(self.model.time_myr)):05d}Ma.png"
        path = Path.cwd() / filename
        plt.imsave(path, np.flipud(np.clip(rgb, 0.0, 1.0)))
        print(f"Mapa salvo em: {path}")
        return path

    def toggle_running(self) -> None:
        self.running = not self.running
        self.pause_button.label.set_text("Pausar" if self.running else "Continuar")
        self.status_message = "Simulacao retomada" if self.running else "Simulacao pausada"
        self._redraw()

    def toggle_boundaries(self) -> None:
        self.show_boundaries = not self.show_boundaries
        self.status_message = "Fronteiras ligadas" if self.show_boundaries else "Fronteiras ocultas"
        self._redraw()

    def toggle_vectors(self) -> None:
        self.show_vectors = not self.show_vectors
        self.status_message = "Vetores ligados" if self.show_vectors else "Vetores ocultos"
        self._redraw()

    def toggle_plate_tint(self) -> None:
        self.show_plate_tint = not self.show_plate_tint
        self.status_message = "Tintas de placas ligadas" if self.show_plate_tint else "Tintas de placas ocultas"
        self._redraw()

    def toggle_elevation_view(self) -> None:
        self.view_mode = "elevation" if self.view_mode != "elevation" else "natural"
        self.status_message = f"Modo de mapa: {self.view_mode}"
        self._redraw()

    def show_plates_view(self) -> None:
        self.view_mode = "plates" if self.view_mode != "plates" else "natural"
        self.status_message = f"Modo de mapa: {self.view_mode}"
        self._redraw()

    def restart(self, random_seed: bool) -> None:
        if random_seed:
            self.current_seed = int(self.seed_rng.integers(1, 2_147_483_647))
        self.model = self._new_model(int(self.plates_slider.val), self.current_seed)
        self.globe_azimuth = -48.0
        self._redraw_count = 0
        self._map_image = None
        self.status_message = "Novo planeta gerado" if random_seed else "Planeta reiniciado"
        self._redraw()

    def _on_plate_count_changed(self, value: float) -> None:
        self.model = self._new_model(int(value), self.current_seed)
        self._map_image = None
        self.status_message = f"Recriado com {int(value)} placas"
        self._redraw()

    def _on_sea_level_changed(self, value: float) -> None:
        self.model.sea_level_offset = float(value)
        self.model.recompute()
        self.status_message = f"Nivel do mar: {value:+.2f}"
        self._redraw()

    def _on_resolution_changed(self, value: float) -> None:
        index = int(value)
        if index == self.resolution_index:
            return

        self.resolution_index = index
        self.model = self._new_model(int(self.plates_slider.val), self.current_seed)
        self._redraw_count = 0
        self._map_image = None
        self.status_message = f"Resolucao: {resolution_label(index)}"
        self._redraw()

    def _on_key_press(self, event) -> None:
        key = (event.key or "").lower()
        if key == " ":
            self.toggle_running()
        elif key == "n":
            self.restart(random_seed=True)
        elif key == "r":
            self.restart(random_seed=False)
        elif key == "m":
            self.save_map()
        elif key == "b":
            self.toggle_boundaries()
        elif key == "v":
            self.toggle_vectors()
        elif key == "g":
            self.toggle_elevation_view()
        elif key == "p":
            self.show_plates_view()
        elif key == "e":
            self.save_elevation_map()
        elif key == "t":
            self.save_plates_map()

    def run(self) -> None:
        print("Abrindo simulacao planetaria. Feche a janela para encerrar.")
        print("Atalhos: espaco pausa, N novo, R reset, M salva PNG 2:1, B fronteiras, V vetores.")
        # Ensure animation persists until display
        self.fig.canvas.draw()
        plt.show()


if QtWidgets is not None:

    class GpuTectonicCanvas(QtWidgets.QWidget):
        """Canvas Qt: renderiza o mapa usando QImage, sem depender de OpenGL."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.model: Optional[PlanetTectonics] = None
            self.rgb: Optional[np.ndarray] = None
            self.show_vectors = True
            self.azimuth = -48.0
            self.status_lines: list[str] = []
            self.setMinimumSize(1100, 680)
            self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground)
            
            # Controle de Interação com Mouse
            self.active_plate_id: Optional[int] = None
            self.drag_start_pos: Optional[QtCore.QPointF] = None
            self.drag_current_pos: Optional[QtCore.QPointF] = None

        def set_scene(
            self,
            model: PlanetTectonics,
            rgb: np.ndarray,
            show_vectors: bool,
            azimuth: float,
            status_lines: list[str],
        ) -> None:
            self.model = model
            self.rgb = rgb
            self.show_vectors = show_vectors
            self.azimuth = azimuth
            self.status_lines = status_lines
            self.update()

        def paintEvent(self, event) -> None:
            if self.model is None or self.rgb is None:
                return

            painter = QtGui.QPainter(self)
            
            width = max(self.width(), 1)
            height = max(self.height(), 1)
            
            # Mapa ocupa toda a largura; o globo 3D fica em uma janela separada.
            map_width = width
            
            # Converter numpy array para QImage (muito rapido, via C++)
            data = np.clip(self.rgb * 255.0, 0, 255).astype(np.uint8)
            h, w, ch = data.shape
            bytes_per_line = ch * w
            qimage = QtGui.QImage(data.data, w, h, bytes_per_line, QtGui.QImage.Format_RGB888)
            
            # No Qt, a origem (0,0) eh no topo-esquerda, entao invertemos o Y do array da simulacao
            qimage = qimage.mirrored(False, True)
            
            target_rect = QtCore.QRect(0, 0, map_width, height)
            painter.drawImage(target_rect, qimage)

            if self.show_vectors:
                self._draw_vectors(painter, map_width, height)

            self._draw_overlay(painter, map_width)
            painter.end()

        def _get_plate_id_at(self, x: float, y: float) -> Optional[int]:
            if self.model is None or self.rgb is None:
                return None
            width = max(self.width(), 1)
            height = max(self.height(), 1)
            actual_y = height - y
            norm_x = (x / width - 0.03) / 0.94
            norm_y = (actual_y / height - 0.08) / 0.84
            if not (0.0 <= norm_x <= 1.0 and 0.0 <= norm_y <= 1.0):
                return None
            grid_y = int(np.clip(norm_y * self.model.height, 0, self.model.height - 1))
            grid_x = int(np.clip(norm_x * self.model.width, 0, self.model.width - 1))
            return int(self.model.plate_ids[grid_y, grid_x])

        def mousePressEvent(self, event) -> None:
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                plate_id = self._get_plate_id_at(event.position().x(), event.position().y())
                if plate_id is not None:
                    self.active_plate_id = plate_id
                    self.drag_start_pos = event.position()
                    self.drag_current_pos = event.position()
                    self.update()

        def mouseMoveEvent(self, event) -> None:
            if self.active_plate_id is not None:
                self.drag_current_pos = event.position()
                self.update()

        def mouseReleaseEvent(self, event) -> None:
            if event.button() == QtCore.Qt.MouseButton.LeftButton and self.active_plate_id is not None:
                plate = self.model.plates[self.active_plate_id]
                dx = event.position().x() - self.drag_start_pos.x()
                dy = -(event.position().y() - self.drag_start_pos.y())
                
                if abs(dx) > 5 or abs(dy) > 5:
                    lon, lat = self.model.plate_lon_lat(plate)
                    future_lon = lon + (dx / self.width()) * 250.0
                    future_lat = np.clip(lat + (dy / self.height()) * 180.0, -89.9, 89.9)
                    
                    z = np.sin(np.radians(future_lat))
                    r = np.cos(np.radians(future_lat))
                    target_seed = np.array([r * np.cos(np.radians(future_lon)), r * np.sin(np.radians(future_lon)), z])
                    
                    away_vector = target_seed - plate.seed * np.dot(plate.seed, target_seed)
                    if np.linalg.norm(away_vector) > 1e-4:
                        away_vector = normalize(away_vector)
                        plate.euler_axis = normalize(np.cross(plate.seed, away_vector))
                        plate.speed = float(np.clip(np.sqrt(dx*dx + dy*dy) * 0.00004, 0.0015, 0.0150))
                
                self.active_plate_id = None
                self.drag_start_pos = None
                self.drag_current_pos = None
                # Se não estava rodando, force update para limpar linha vermelha
                self.update()

        def _draw_vectors(self, painter: QtGui.QPainter, map_width: int, height: int) -> None:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for plate in self.model.plates:
                # Se for a placa em interacao de drag
                if self.active_plate_id == plate.plate_id and self.drag_current_pos is not None:
                    painter.setPen(QtGui.QPen(QtGui.QColor(255, 60, 60, 255), 4.0))
                    painter.drawLine(int(self.drag_start_pos.x()), int(self.drag_start_pos.y()), 
                                     int(self.drag_current_pos.x()), int(self.drag_current_pos.y()))
                    continue

                painter.setPen(QtGui.QPen(QtGui.QColor(10, 12, 14, 200), 2.0))
                lon, lat = self.model.plate_lon_lat(plate)
                future_lon, future_lat = self.model.plate_future_lon_lat(plate, scale=95.0)
                delta_lon = future_lon - lon
                if delta_lon > 180.0:
                    future_lon -= 360.0
                elif delta_lon < -180.0:
                    future_lon += 360.0
                if abs(future_lon - lon) > 110.0:
                    continue

                x0 = (0.03 + ((lon + 180.0) / 360.0) * 0.94) * map_width
                y0 = (0.08 + ((lat + 90.0) / 180.0) * 0.84) * height
                x1 = (0.03 + ((future_lon + 180.0) / 360.0) * 0.94) * map_width
                y1 = (0.08 + ((future_lat + 90.0) / 180.0) * 0.84) * height
                # Invertendo Y porque no QPainter o Y cresce para baixo
                painter.drawLine(int(x0), int(height - y0), int(x1), int(height - y1))

        def _draw_overlay(self, painter: QtGui.QPainter, map_width: int) -> None:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QColor(245, 248, 248))
            title_font = QtGui.QFont("Sans Serif", 12, QtGui.QFont.Weight.Bold)
            painter.setFont(title_font)
            painter.drawText(24, 32, "Simulador de Placas Tectonicas")

            font = QtGui.QFont("Monospace", 9)
            painter.setFont(font)
            background = QtGui.QColor(12, 18, 22, 185)
            panel_x = map_width - 400
            panel_y = self.height() - 256
            painter.fillRect(panel_x, panel_y, 380, 236, background)
            painter.setPen(QtGui.QColor(235, 238, 235))
            y = panel_y + 24
            for line in self.status_lines:
                painter.drawText(panel_x + 14, y, line)
                y += 18


    class Globe3DWidget(QtWidgets.QWidget):
        """Globo 3D em janela separada, renderizado sem depender de OpenGL."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.model: Optional[PlanetTectonics] = None
            self.texture_rgb: Optional[np.ndarray] = None
            self.rotation_x = -17.0
            self.rotation_y = -48.0
            self.zoom = 1.0
            self._manual_rotation = False
            self._last_mouse_pos: Optional[QtCore.QPointF] = None
            self._dragging = False
            self._spin_velocity_x = 0.0
            self._spin_velocity_y = 0.0
            self._globe_rect = QtCore.QRectF()
            self._last_qimage: Optional[QtGui.QImage] = None
            self._inertia_timer = QtCore.QTimer(self)
            self._inertia_timer.setInterval(16)
            self._inertia_timer.timeout.connect(self._apply_inertia)
            self.setMinimumSize(520, 520)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)

        def set_scene(self, model: PlanetTectonics, rgb: np.ndarray, azimuth: float) -> None:
            self.model = model
            self.texture_rgb = np.ascontiguousarray(np.clip(rgb * 255.0, 0, 255).astype(np.uint8))
            if not self._manual_rotation:
                self.rotation_y = float(azimuth)
            self.update()

        def paintEvent(self, event) -> None:
            painter = QtGui.QPainter(self)
            painter.fillRect(self.rect(), QtGui.QColor("#071016"))

            if self.model is None or self.texture_rgb is None:
                painter.setPen(QtGui.QColor("#dfe9eb"))
                painter.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "Aguardando textura do planeta...")
                painter.end()
                return

            margin = 28
            diameter = int(max(96, min(self.width(), self.height()) - margin * 2))
            diameter = int(np.clip(diameter * self.zoom, 96, max(self.width(), self.height()) * 1.7))
            image = self._render_globe_image(diameter)
            x = int((self.width() - image.width()) * 0.5)
            y = int((self.height() - image.height()) * 0.5)
            self._globe_rect = QtCore.QRectF(x, y, image.width(), image.height())
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(x, y, image)
            painter.setPen(QtGui.QColor(220, 232, 235, 210))
            painter.drawText(16, self.height() - 18, "arraste para girar | roda para zoom | duplo clique para reset")
            painter.end()

        def _render_globe_image(self, diameter: int) -> QtGui.QImage:
            assert self.model is not None and self.texture_rgb is not None

            size = int(np.clip(diameter, 96, 900))
            center = (size - 1) * 0.5
            radius = size * 0.48
            yy, xx = np.mgrid[0:size, 0:size]
            sx = (xx - center) / radius
            sy = -(yy - center) / radius
            disk = sx * sx + sy * sy
            mask = disk <= 1.0
            sz = np.zeros_like(sx)
            sz[mask] = np.sqrt(1.0 - disk[mask])

            yaw = np.radians(self.rotation_y)
            pitch = np.radians(self.rotation_x)
            cos_yaw, sin_yaw = np.cos(yaw), np.sin(yaw)
            cos_pitch, sin_pitch = np.cos(pitch), np.sin(pitch)

            x1 = sx * cos_yaw + sz * sin_yaw
            z1 = -sx * sin_yaw + sz * cos_yaw
            y1 = sy
            world_x = x1
            world_y = y1 * cos_pitch - z1 * sin_pitch
            world_z = y1 * sin_pitch + z1 * cos_pitch

            lon = np.arctan2(world_x, world_z)
            lat = np.arcsin(np.clip(world_y, -1.0, 1.0))
            tex_h, tex_w, _channels = self.texture_rgb.shape
            tex_x = ((lon + np.pi) / (2.0 * np.pi) * tex_w).astype(np.int32) % tex_w
            tex_y = np.clip(((lat + np.pi / 2.0) / np.pi * (tex_h - 1)).astype(np.int32), 0, tex_h - 1)

            sampled = self.texture_rgb[tex_y, tex_x].astype(float)
            light = normalize(np.array([-0.38, 0.46, 0.80]))
            light_dot = sx * light[0] + sy * light[1] + sz * light[2]
            shade = np.clip(0.48 + light_dot * 0.62, 0.30, 1.18)
            shade *= 0.74 + sz * 0.26
            atmosphere = np.clip((1.0 - sz) ** 2 * 0.32, 0.0, 0.32)
            globe_rgb = sampled * shade[..., None]
            globe_rgb = globe_rgb * (1.0 - atmosphere[..., None]) + np.array([88.0, 158.0, 190.0]) * atmosphere[..., None]

            background = np.zeros((size, size, 3), dtype=np.uint8)
            background[:] = np.array([7, 16, 22], dtype=np.uint8)
            background[mask] = np.clip(globe_rgb[mask], 0, 255).astype(np.uint8)

            edge = mask & (disk > 0.94)
            background[edge] = np.clip(background[edge].astype(float) * 0.82 + np.array([40, 86, 105]) * 0.18, 0, 255)
            self._last_qimage = QtGui.QImage(
                background.data,
                size,
                size,
                size * 3,
                QtGui.QImage.Format.Format_RGB888,
            ).copy()
            return self._last_qimage

        def mousePressEvent(self, event) -> None:
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                if not self._point_inside_globe(event.position()):
                    return
                self._inertia_timer.stop()
                self._last_mouse_pos = event.position()
                self._dragging = True
                self._spin_velocity_x = 0.0
                self._spin_velocity_y = 0.0
                self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            elif event.button() == QtCore.Qt.MouseButton.RightButton:
                self.reset_view()

        def mouseMoveEvent(self, event) -> None:
            if self._last_mouse_pos is None or not self._dragging:
                return

            pos = event.position()
            delta = pos - self._last_mouse_pos
            sensitivity = self._drag_sensitivity(event.modifiers())
            yaw_delta = float(delta.x()) * sensitivity
            pitch_delta = float(delta.y()) * sensitivity
            self.rotation_y += yaw_delta
            self.rotation_x = float(np.clip(self.rotation_x + pitch_delta, -84.0, 84.0))
            self._spin_velocity_y = yaw_delta
            self._spin_velocity_x = pitch_delta
            self._manual_rotation = True
            self._last_mouse_pos = pos
            self.update()

        def mouseReleaseEvent(self, event) -> None:
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self._last_mouse_pos = None
                self._dragging = False
                self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
                if abs(self._spin_velocity_x) + abs(self._spin_velocity_y) > 0.18:
                    self._inertia_timer.start()

        def wheelEvent(self, event) -> None:
            steps = event.angleDelta().y() / 120.0
            if abs(steps) < 1e-6 and not event.pixelDelta().isNull():
                steps = event.pixelDelta().y() / 80.0
            self.zoom = float(np.clip(self.zoom * np.exp(steps * 0.085), 0.62, 1.75))
            self.update()

        def mouseDoubleClickEvent(self, event) -> None:
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self.reset_view()

        def leaveEvent(self, event) -> None:
            if not self._dragging:
                self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            super().leaveEvent(event)

        def reset_view(self) -> None:
            self._inertia_timer.stop()
            self.rotation_x = -17.0
            self.rotation_y = -48.0
            self.zoom = 1.0
            self._manual_rotation = False
            self._spin_velocity_x = 0.0
            self._spin_velocity_y = 0.0
            self._dragging = False
            self._last_mouse_pos = None
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            self.update()

        def _point_inside_globe(self, pos: QtCore.QPointF) -> bool:
            if self._globe_rect.isNull():
                return True

            center = self._globe_rect.center()
            radius = min(self._globe_rect.width(), self._globe_rect.height()) * 0.5
            dx = pos.x() - center.x()
            dy = pos.y() - center.y()
            return dx * dx + dy * dy <= radius * radius

        def _drag_sensitivity(self, modifiers) -> float:
            diameter = max(float(self._globe_rect.width()), 160.0)
            sensitivity = 220.0 / diameter
            if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
                sensitivity *= 0.35
            if modifiers & QtCore.Qt.KeyboardModifier.ControlModifier:
                sensitivity *= 1.85
            return float(np.clip(sensitivity, 0.18, 0.62))

        def _apply_inertia(self) -> None:
            self.rotation_y += self._spin_velocity_y
            self.rotation_x = float(np.clip(self.rotation_x + self._spin_velocity_x, -84.0, 84.0))
            self._spin_velocity_y *= 0.925
            self._spin_velocity_x *= 0.925
            if abs(self._spin_velocity_x) + abs(self._spin_velocity_y) < 0.035:
                self._inertia_timer.stop()
            self.update()


    class Globe3DWindow(QtWidgets.QMainWindow):
        """Janela separada para a visualizacao 3D do planeta."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Globo 3D do planeta")
            self.globe = Globe3DWidget(self)
            self.setCentralWidget(self.globe)
            self.resize(620, 620)

        def set_scene(self, model: PlanetTectonics, rgb: np.ndarray, azimuth: float) -> None:
            self.globe.set_scene(model, rgb, azimuth)


    class GpuTectonicWindow(QtWidgets.QMainWindow):
        """Janela Qt com simulacao CPU vetorizada e renderizacao nativa."""

        def __init__(self, config: AppConfig = AppConfig()):
            super().__init__()
            self.config = config
            self.seed_rng = np.random.default_rng(config.seed)
            self.current_seed = config.seed
            self.running = False
            self.show_boundaries = False
            self.show_vectors = False
            self.show_plate_tint = False
            self.view_mode = "natural"
            self.resolution_index = default_resolution_index(config.map_width, config.map_height)
            self.azimuth = -48.0
            self.status_message = "Renderizacao Qt ativa"
            self._simulating = False
            self.model = self._new_model(config.num_plates, self.current_seed)
            self.current_rgb = self.model.display_rgb(
                self.show_boundaries,
                self.show_plate_tint,
                self.view_mode,
            )

            self.canvas = GpuTectonicCanvas(self)
            self.globe_window: Optional[Globe3DWindow] = None
            self.setWindowTitle("Planeta tectonico - Qt")
            self._build_ui()
            self._connect_events()
            self._open_globe_window()
            self._sync_canvas()

            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self._tick)
            self.timer.start(config.interval_ms)

        def _new_model(self, num_plates: int, seed: int) -> PlanetTectonics:
            offset = 0.0 if not hasattr(self, "sea_slider") else self.sea_slider.value() / 100.0
            _name, width, height = RESOLUTION_LEVELS[self.resolution_index]
            return PlanetTectonics(
                width=width,
                height=height,
                num_plates=num_plates,
                seed=seed,
                dt_myr=self.config.dt_myr,
                sea_level_offset=offset,
            )

        def _build_ui(self) -> None:
            central = QtWidgets.QWidget(self)
            layout = QtWidgets.QVBoxLayout(central)
            layout.setContentsMargins(8, 8, 8, 8)
            layout.addWidget(self.canvas, stretch=1)

            controls = QtWidgets.QHBoxLayout()
            self.pause_button = QtWidgets.QPushButton("Continuar")
            self.direction_button = QtWidgets.QPushButton("Mudar Direcoes")
            self.new_button = QtWidgets.QPushButton("Novo")
            self.reset_button = QtWidgets.QPushButton("Reset")
            self.save_button = QtWidgets.QPushButton("Salvar 2:1")
            self.elevation_save_button = QtWidgets.QPushButton("Salvar elev.")
            self.plates_save_button = QtWidgets.QPushButton("Salvar placas")
            self.boundary_button = QtWidgets.QPushButton("Fronteiras")
            self.vector_button = QtWidgets.QPushButton("Vetores")
            self.tint_button = QtWidgets.QPushButton("Placas")
            self.elevation_button = QtWidgets.QPushButton("Elevacao")

            for button in [
                self.pause_button,
                self.direction_button,
                self.new_button,
                self.reset_button,
                self.save_button,
                self.elevation_save_button,
                self.plates_save_button,
                self.boundary_button,
                self.vector_button,
                self.tint_button,
                self.elevation_button,
            ]:
                controls.addWidget(button)

            self.speed_slider = self._make_qslider(1, 28, 2)
            self.plate_slider = self._make_qslider(12, 24, self.config.num_plates)
            self.sea_slider = self._make_qslider(int(SEA_LEVEL_MIN * 100), int(SEA_LEVEL_MAX * 100), 0)
            self.resolution_slider = self._make_qslider(0, len(RESOLUTION_LEVELS) - 1, self.resolution_index)
            controls.addWidget(QtWidgets.QLabel("velocidade"))
            controls.addWidget(self.speed_slider)
            controls.addWidget(QtWidgets.QLabel("placas"))
            controls.addWidget(self.plate_slider)
            controls.addWidget(QtWidgets.QLabel("mar"))
            controls.addWidget(self.sea_slider)
            controls.addWidget(QtWidgets.QLabel("res"))
            controls.addWidget(self.resolution_slider)
            layout.addLayout(controls)
            self.setCentralWidget(central)

        def _make_qslider(self, minimum: int, maximum: int, value: int):
            slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
            slider.setRange(minimum, maximum)
            slider.setValue(value)
            slider.setMinimumWidth(115)
            return slider

        def _open_globe_window(self) -> None:
            try:
                self.globe_window = Globe3DWindow(self)
                self.globe_window.show()
                self.status_message = "Mapa 2D + globo 3D separados"
            except Exception as exc:
                self.globe_window = None
                self.status_message = f"globo 3D indisponivel: {exc}"

        def _connect_events(self) -> None:
            self.pause_button.clicked.connect(self.toggle_running)
            self.direction_button.clicked.connect(self.change_directions)
            self.new_button.clicked.connect(lambda: self.restart(random_seed=True))
            self.reset_button.clicked.connect(lambda: self.restart(random_seed=False))
            self.save_button.clicked.connect(self.save_map)
            self.elevation_save_button.clicked.connect(self.save_elevation_map)
            self.plates_save_button.clicked.connect(self.save_plates_map)
            self.boundary_button.clicked.connect(self.toggle_boundaries)
            self.vector_button.clicked.connect(self.toggle_vectors)
            self.tint_button.clicked.connect(self.toggle_plate_tint)
            self.elevation_button.clicked.connect(self.toggle_elevation_view)
            self.plate_slider.valueChanged.connect(self._on_plate_count_changed)
            self.sea_slider.valueChanged.connect(self._on_sea_level_changed)
            self.resolution_slider.valueChanged.connect(self._on_resolution_changed)

        def _tick(self) -> None:
            if self._simulating:
                return

            self._simulating = True
            if self.running:
                try:
                    steps = int(self.speed_slider.value())
                    self.model.step(steps)
                    self.azimuth = (self.azimuth + 0.9 * steps) % 360.0
                finally:
                    self._simulating = False
            else:
                self._simulating = False
            self._sync_canvas()

        def _sync_canvas(self) -> None:
            self.current_rgb = self.model.display_rgb(
                self.show_boundaries,
                self.show_plate_tint,
                self.view_mode,
            )
            self.canvas.set_scene(
                self.model,
                self.current_rgb,
                self.show_vectors,
                self.azimuth,
                self._status_lines(),
            )
            if self.globe_window is not None and self.globe_window.isVisible():
                self.globe_window.set_scene(self.model, self.current_rgb, self.azimuth)

        def _status_lines(self) -> list[str]:
            stats = self.model.stats
            total_boundary = max(stats["total_boundary"], 1)
            land = stats["land_fraction"] * 100.0
            return [
                f"estado: {'rodando' if self.running else 'pausado'}",
                f"seed: {self.current_seed} | tempo: {self.model.time_myr:.1f} Ma",
                f"res: {self.model.width}x{self.model.height}",
                f"placas: {self.model.num_plates} | mapa: {self.view_mode} | terra: {land:.1f}%",
                (
                    "areas placa maior/mediana/menor: "
                    f"{stats['largest_plate'] * 100:.1f}% / "
                    f"{stats['median_plate'] * 100:.1f}% / "
                    f"{stats['smallest_plate'] * 100:.1f}%"
                ),
                (
                    "bordas conv/trans/div: "
                    f"{stats['convergent'] / total_boundary * 100:.0f}% / "
                    f"{stats['transform'] / total_boundary * 100:.0f}% / "
                    f"{stats['divergent'] / total_boundary * 100:.0f}%"
                ),
                (
                    f"chuva: {stats['mean_precipitation']:.2f} | "
                    f"rios: {stats['river_activity'] * 100:.1f}% | "
                    f"oceano: {stats['mean_ocean_age'] * 240:.0f} Ma"
                ),
                f"gelo terra/mar: {stats['land_ice_fraction'] * 100:.1f}% / {stats['sea_ice_fraction'] * 100:.1f}%",
                f"hotspots: {stats['hotspots']} | orogenia: {stats['orogeny_memory']:.2f}",
                f"evento: {stats['last_event']}",
                self.status_message,
                "teclas: espaco, N, R, M, B, V, G, P, E, T, D",
            ]

        def change_directions(self) -> None:
            self.model.change_plate_directions()
            self.status_message = "Direcoes das placas alteradas"
            self._sync_canvas()

        def save_map(self) -> Path:
            export = np.flipud(np.clip(self.current_rgb, 0.0, 1.0))
            filename = (
                f"mapa_tectonico_2x1_seed{self.current_seed}_"
                f"{int(round(self.model.time_myr)):05d}Ma.png"
            )
            path = Path.cwd() / filename
            plt.imsave(path, export)
            self.status_message = f"salvo: {filename}"
            print(f"Mapa 2:1 salvo em: {path}")
            self._sync_canvas()
            return path

        def save_elevation_map(self) -> Path:
            path = self._save_rgb(self.model.elevation_grayscale_rgb(), "elevacao_grayscale")
            self.status_message = f"salvo elevacao: {path.name}"
            self._sync_canvas()
            return path

        def save_plates_map(self) -> Path:
            path = self._save_rgb(self.model.plates_rgb(show_boundaries=True), "placas_tectonicas")
            self.status_message = f"salvo placas: {path.name}"
            self._sync_canvas()
            return path

        def _save_rgb(self, rgb: np.ndarray, prefix: str) -> Path:
            filename = f"{prefix}_seed{self.current_seed}_{int(round(self.model.time_myr)):05d}Ma.png"
            path = Path.cwd() / filename
            plt.imsave(path, np.flipud(np.clip(rgb, 0.0, 1.0)))
            print(f"Mapa salvo em: {path}")
            return path

        def toggle_running(self) -> None:
            self.running = not self.running
            self.pause_button.setText("Pausar" if self.running else "Continuar")
            self.status_message = "simulacao retomada" if self.running else "simulacao pausada"
            self._sync_canvas()

        def toggle_boundaries(self) -> None:
            self.show_boundaries = not self.show_boundaries
            self.status_message = "fronteiras ligadas" if self.show_boundaries else "fronteiras ocultas"
            self._sync_canvas()

        def toggle_vectors(self) -> None:
            self.show_vectors = not self.show_vectors
            self.status_message = "vetores ligados" if self.show_vectors else "vetores ocultos"
            self._sync_canvas()

        def toggle_plate_tint(self) -> None:
            self.show_plate_tint = not self.show_plate_tint
            self.status_message = "cores de placas ligadas" if self.show_plate_tint else "cores de placas ocultas"
            self._sync_canvas()

        def toggle_elevation_view(self) -> None:
            self.view_mode = "elevation" if self.view_mode != "elevation" else "natural"
            self.status_message = f"modo de mapa: {self.view_mode}"
            self._sync_canvas()

        def show_plates_view(self) -> None:
            self.view_mode = "plates" if self.view_mode != "plates" else "natural"
            self.status_message = f"modo de mapa: {self.view_mode}"
            self._sync_canvas()

        def restart(self, random_seed: bool) -> None:
            if random_seed:
                self.current_seed = int(self.seed_rng.integers(1, 2_147_483_647))
            self.model = self._new_model(int(self.plate_slider.value()), self.current_seed)
            self.azimuth = -48.0
            self.status_message = "novo planeta gerado" if random_seed else "planeta reiniciado"
            self._sync_canvas()

        def _on_plate_count_changed(self, value: int) -> None:
            self.model = self._new_model(int(value), self.current_seed)
            self.status_message = f"recriado com {int(value)} placas"
            self._sync_canvas()

        def _on_sea_level_changed(self, value: int) -> None:
            self.model.sea_level_offset = float(value) / 100.0
            self.model.recompute()
            self.status_message = f"nivel do mar: {float(value) / 100.0:+.2f}"
            self._sync_canvas()

        def _on_resolution_changed(self, value: int) -> None:
            if int(value) == self.resolution_index:
                return

            self.resolution_index = int(value)
            self.model = self._new_model(int(self.plate_slider.value()), self.current_seed)
            self.status_message = f"resolucao: {resolution_label(self.resolution_index)}"
            self._sync_canvas()

        def keyPressEvent(self, event) -> None:
            key = event.key()
            if key == QtCore.Qt.Key.Key_Space:
                self.toggle_running()
            elif key == QtCore.Qt.Key.Key_N:
                self.restart(random_seed=True)
            elif key == QtCore.Qt.Key.Key_R:
                self.restart(random_seed=False)
            elif key == QtCore.Qt.Key.Key_M:
                self.save_map()
            elif key == QtCore.Qt.Key.Key_B:
                self.toggle_boundaries()
            elif key == QtCore.Qt.Key.Key_V:
                self.toggle_vectors()
            elif key == QtCore.Qt.Key.Key_G:
                self.toggle_elevation_view()
            elif key == QtCore.Qt.Key.Key_P:
                self.show_plates_view()
            elif key == QtCore.Qt.Key.Key_E:
                self.save_elevation_map()
            elif key == QtCore.Qt.Key.Key_T:
                self.save_plates_map()
            elif key == QtCore.Qt.Key.Key_D:
                self.change_directions()
            else:
                super().keyPressEvent(event)

        def closeEvent(self, event) -> None:
            if self.globe_window is not None:
                self.globe_window.close()
            super().closeEvent(event)


def run_gpu_app(config: AppConfig) -> bool:
    if QtWidgets is None:
        print("PySide6 nao instalado.")
        return False

    try:
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
        window = GpuTectonicWindow(config)
        window.resize(1440, 850)
        window.show()
        print("Mapa 2D nativo ativo; globo 3D em janela separada.")
        print("Use --cpu se quiser forcar o modo Matplotlib.")
        app.exec()
        return True
    except Exception as exc:
        print(f"Nao foi possivel iniciar a janela GPU: {exc}")
        return False


if QtQuickWidgets is not None and QQuickImageProvider is not None:

    class PlanetImageProvider(QQuickImageProvider):
        """Entrega a textura do planeta para o scene graph Qt Quick/RHI."""

        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self.image = QtGui.QImage(2, 1, QtGui.QImage.Format.Format_RGB888)

        def set_rgb(self, rgb: np.ndarray) -> None:
            data = np.ascontiguousarray(np.flipud(np.clip(rgb * 255.0, 0, 255).astype(np.uint8)))
            height, width, _channels = data.shape
            image = QtGui.QImage(data.data, width, height, width * 3, QtGui.QImage.Format.Format_RGB888)
            self.image = image.copy()

        def requestImage(self, _id, size, requested_size):  # noqa: N802 - assinatura Qt
            image = self.image
            if requested_size.isValid():
                image = image.scaled(
                    requested_size,
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
            size.setWidth(image.width())
            size.setHeight(image.height())
            return image


    class VulkanTectonicWindow(QtWidgets.QMainWindow):
        """Janela Qt Quick pedindo backend Vulkan via QRhi/scene graph."""

        QML = b"""
import QtQuick

Rectangle {
    id: root
    color: "#071016"
    property int frameId: 0
    property string infoText: ""
    property string backendText: "Vulkan"

    Image {
        id: mapImage
        anchors.fill: parent
        anchors.margins: 18
        fillMode: Image.PreserveAspectFit
        smooth: true
        cache: false
        source: "image://planet/map_" + root.frameId
    }

    Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.margins: 20
        radius: 6
        color: "#111a20dd"
        width: 360
        height: info.implicitHeight + 24

        Text {
            id: info
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.margins: 12
            color: "#eef3f1"
            font.family: "monospace"
            font.pixelSize: 14
            text: root.infoText
        }
    }

    Text {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 22
        color: "#eef3f1"
        font.pixelSize: 15
        font.bold: true
        text: root.backendText
    }
}
"""

        def __init__(self, config: AppConfig = AppConfig()):
            super().__init__()
            self.config = config
            self.seed_rng = np.random.default_rng(config.seed)
            self.current_seed = config.seed
            self.running = True
            self.show_boundaries = False
            self.show_vectors = False
            self.show_plate_tint = False
            self.view_mode = "natural"
            self.resolution_index = default_resolution_index(config.map_width, config.map_height)
            self.status_message = "Vulkan solicitado"
            self._simulating = False
            self.frame_id = 0
            self.model = self._new_model(config.num_plates, self.current_seed)
            self.current_rgb = self.model.display_rgb(
                self.show_boundaries,
                self.show_plate_tint,
                self.view_mode,
            )

            self.provider = PlanetImageProvider()
            self.quick = QtQuickWidgets.QQuickWidget(self)
            self.quick.engine().addImageProvider("planet", self.provider)
            self.quick.setResizeMode(QtQuickWidgets.QQuickWidget.ResizeMode.SizeRootObjectToView)
            self.quick.setClearColor(QtGui.QColor("#071016"))
            qml_url = QtCore.QUrl("inline:tectonic-vulkan.qml")
            component = QtQml.QQmlComponent(self.quick.engine())
            component.setData(QtCore.QByteArray(self.QML), qml_url)
            root = component.create()
            if root is None:
                errors = "; ".join(error.toString() for error in component.errors())
                raise RuntimeError(f"Erro no QML Vulkan: {errors}")
            self.quick.setContent(qml_url, component, root)

            self.setWindowTitle("Planeta tectonico - Vulkan/Qt RHI")
            self._build_ui()
            self._connect_events()
            self._sync_quick()

            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self._tick)
            self.timer.start(config.interval_ms)

        def _new_model(self, num_plates: int, seed: int) -> PlanetTectonics:
            offset = 0.0 if not hasattr(self, "sea_slider") else self.sea_slider.value() / 100.0
            _name, width, height = RESOLUTION_LEVELS[self.resolution_index]
            return PlanetTectonics(
                width=width,
                height=height,
                num_plates=num_plates,
                seed=seed,
                dt_myr=self.config.dt_myr,
                sea_level_offset=offset,
            )

        def _build_ui(self) -> None:
            central = QtWidgets.QWidget(self)
            layout = QtWidgets.QVBoxLayout(central)
            layout.setContentsMargins(8, 8, 8, 8)
            layout.addWidget(self.quick, stretch=1)

            controls = QtWidgets.QHBoxLayout()
            self.pause_button = QtWidgets.QPushButton("Pausar")
            self.new_button = QtWidgets.QPushButton("Novo")
            self.reset_button = QtWidgets.QPushButton("Reset")
            self.save_button = QtWidgets.QPushButton("Salvar 2:1")
            self.elevation_save_button = QtWidgets.QPushButton("Salvar elev.")
            self.plates_save_button = QtWidgets.QPushButton("Salvar placas")
            self.boundary_button = QtWidgets.QPushButton("Fronteiras")
            self.elevation_button = QtWidgets.QPushButton("Elevacao")
            self.plates_button = QtWidgets.QPushButton("Ver placas")
            for button in [
                self.pause_button,
                self.new_button,
                self.reset_button,
                self.save_button,
                self.elevation_save_button,
                self.plates_save_button,
                self.boundary_button,
                self.elevation_button,
                self.plates_button,
            ]:
                controls.addWidget(button)

            self.speed_slider = self._make_qslider(1, 36, 2)
            self.plate_slider = self._make_qslider(12, 24, self.config.num_plates)
            self.sea_slider = self._make_qslider(int(SEA_LEVEL_MIN * 100), int(SEA_LEVEL_MAX * 100), 0)
            self.resolution_slider = self._make_qslider(0, len(RESOLUTION_LEVELS) - 1, self.resolution_index)
            controls.addWidget(QtWidgets.QLabel("velocidade"))
            controls.addWidget(self.speed_slider)
            controls.addWidget(QtWidgets.QLabel("placas"))
            controls.addWidget(self.plate_slider)
            controls.addWidget(QtWidgets.QLabel("mar"))
            controls.addWidget(self.sea_slider)
            controls.addWidget(QtWidgets.QLabel("res"))
            controls.addWidget(self.resolution_slider)
            layout.addLayout(controls)
            self.setCentralWidget(central)

        def _make_qslider(self, minimum: int, maximum: int, value: int):
            slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
            slider.setRange(minimum, maximum)
            slider.setValue(value)
            slider.setMinimumWidth(105)
            return slider

        def _connect_events(self) -> None:
            self.pause_button.clicked.connect(self.toggle_running)
            self.new_button.clicked.connect(lambda: self.restart(random_seed=True))
            self.reset_button.clicked.connect(lambda: self.restart(random_seed=False))
            self.save_button.clicked.connect(self.save_map)
            self.elevation_save_button.clicked.connect(self.save_elevation_map)
            self.plates_save_button.clicked.connect(self.save_plates_map)
            self.boundary_button.clicked.connect(self.toggle_boundaries)
            self.elevation_button.clicked.connect(self.toggle_elevation_view)
            self.plates_button.clicked.connect(self.show_plates_view)
            self.plate_slider.valueChanged.connect(self._on_plate_count_changed)
            self.sea_slider.valueChanged.connect(self._on_sea_level_changed)
            self.resolution_slider.valueChanged.connect(self._on_resolution_changed)

        def _tick(self) -> None:
            if self._simulating:
                return

            self._simulating = True
            if self.running:
                try:
                    self.model.step(int(self.speed_slider.value()))
                finally:
                    self._simulating = False
            else:
                self._simulating = False
            self._sync_quick()

        def _sync_quick(self) -> None:
            self.current_rgb = self.model.display_rgb(
                self.show_boundaries,
                self.show_plate_tint,
                self.view_mode,
            )
            self.provider.set_rgb(self.current_rgb)
            self.frame_id += 1
            root = self.quick.rootObject()
            if root is not None:
                root.setProperty("frameId", self.frame_id)
                root.setProperty("infoText", "\n".join(self._status_lines()))
                root.setProperty("backendText", self._backend_text())
            self.quick.update()

        def _backend_text(self) -> str:
            api = QtQuick.QQuickWindow.graphicsApi()
            if api == QSGRendererInterface.GraphicsApi.Vulkan:
                return "Vulkan/Qt RHI"
            return f"Qt RHI fallback: {api.name}"

        def _status_lines(self) -> list[str]:
            stats = self.model.stats
            land = stats["land_fraction"] * 100.0
            return [
                f"estado: {'rodando' if self.running else 'pausado'}",
                f"seed: {self.current_seed} | tempo: {self.model.time_myr:.1f} Ma",
                f"res: {self.model.width}x{self.model.height}",
                f"placas: {self.model.num_plates} | mapa: {self.view_mode}",
                f"terra: {land:.1f}% | declividade: {stats['mean_slope']:.3f}",
                (
                    f"chuva: {stats['mean_precipitation']:.2f} | "
                    f"rios: {stats['river_activity'] * 100:.1f}% | "
                    f"oceano: {stats['mean_ocean_age'] * 240:.0f} Ma"
                ),
                f"gelo terra/mar: {stats['land_ice_fraction'] * 100:.1f}% / {stats['sea_ice_fraction'] * 100:.1f}%",
                (
                    "areas maior/mediana/menor: "
                    f"{stats['largest_plate'] * 100:.1f}% / "
                    f"{stats['median_plate'] * 100:.1f}% / "
                    f"{stats['smallest_plate'] * 100:.2f}%"
                ),
                f"hotspots: {stats['hotspots']} | orogenia: {stats['orogeny_memory']:.2f}",
                f"evento: {stats['last_event']}",
                self.status_message,
                "teclas: espaco, N, R, M, B, G, P, E, T",
            ]

        def save_map(self) -> Path:
            return self._save_rgb(self.current_rgb, "mapa_tectonico_2x1")

        def save_elevation_map(self) -> Path:
            return self._save_rgb(self.model.elevation_grayscale_rgb(), "elevacao_grayscale")

        def save_plates_map(self) -> Path:
            return self._save_rgb(self.model.plates_rgb(show_boundaries=True), "placas_tectonicas")

        def _save_rgb(self, rgb: np.ndarray, prefix: str) -> Path:
            filename = f"{prefix}_seed{self.current_seed}_{int(round(self.model.time_myr)):05d}Ma.png"
            path = Path.cwd() / filename
            plt.imsave(path, np.flipud(np.clip(rgb, 0.0, 1.0)))
            self.status_message = f"salvo: {filename}"
            print(f"Mapa salvo em: {path}")
            self._sync_quick()
            return path

        def toggle_running(self) -> None:
            self.running = not self.running
            self.pause_button.setText("Pausar" if self.running else "Continuar")
            self.status_message = "simulacao retomada" if self.running else "simulacao pausada"
            self._sync_quick()

        def toggle_boundaries(self) -> None:
            self.show_boundaries = not self.show_boundaries
            self.status_message = "fronteiras ligadas" if self.show_boundaries else "fronteiras ocultas"
            self._sync_quick()

        def toggle_elevation_view(self) -> None:
            self.view_mode = "elevation" if self.view_mode != "elevation" else "natural"
            self.status_message = f"modo de mapa: {self.view_mode}"
            self._sync_quick()

        def show_plates_view(self) -> None:
            self.view_mode = "plates" if self.view_mode != "plates" else "natural"
            self.status_message = f"modo de mapa: {self.view_mode}"
            self._sync_quick()

        def restart(self, random_seed: bool) -> None:
            if random_seed:
                self.current_seed = int(self.seed_rng.integers(1, 2_147_483_647))
            self.model = self._new_model(int(self.plate_slider.value()), self.current_seed)
            self.status_message = "novo planeta gerado" if random_seed else "planeta reiniciado"
            self._sync_quick()

        def _on_plate_count_changed(self, value: int) -> None:
            self.model = self._new_model(int(value), self.current_seed)
            self.status_message = f"recriado com {int(value)} placas"
            self._sync_quick()

        def _on_sea_level_changed(self, value: int) -> None:
            self.model.sea_level_offset = float(value) / 100.0
            self.model.recompute()
            self.status_message = f"nivel do mar: {float(value) / 100.0:+.2f}"
            self._sync_quick()

        def _on_resolution_changed(self, value: int) -> None:
            if int(value) == self.resolution_index:
                return

            self.resolution_index = int(value)
            self.model = self._new_model(int(self.plate_slider.value()), self.current_seed)
            self.status_message = f"resolucao: {resolution_label(self.resolution_index)}"
            self._sync_quick()

        def keyPressEvent(self, event) -> None:
            key = event.key()
            if key == QtCore.Qt.Key.Key_Space:
                self.toggle_running()
            elif key == QtCore.Qt.Key.Key_N:
                self.restart(random_seed=True)
            elif key == QtCore.Qt.Key.Key_R:
                self.restart(random_seed=False)
            elif key == QtCore.Qt.Key.Key_M:
                self.save_map()
            elif key == QtCore.Qt.Key.Key_B:
                self.toggle_boundaries()
            elif key == QtCore.Qt.Key.Key_G:
                self.toggle_elevation_view()
            elif key == QtCore.Qt.Key.Key_P:
                self.show_plates_view()
            elif key == QtCore.Qt.Key.Key_E:
                self.save_elevation_map()
            elif key == QtCore.Qt.Key.Key_T:
                self.save_plates_map()
            else:
                super().keyPressEvent(event)


def run_vulkan_app(config: AppConfig) -> bool:
    if GPU_IMPORT_ERROR is not None or QtWidgets is None or QtQuickWidgets is None:
        print(f"Vulkan/Qt indisponivel: {GPU_IMPORT_ERROR}")
        return False

    try:
        os.environ.setdefault("QSG_RHI_BACKEND", "vulkan")
        QtQuick.QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Vulkan)
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
        window = VulkanTectonicWindow(config)
        window.resize(1440, 850)
        window.show()
        print("Renderizacao Vulkan solicitada via Qt Quick/QRhi.")
        print("Se o driver nao aceitar Vulkan, o Qt informa fallback na tela.")
        app.exec()
        return True
    except Exception as exc:
        print(f"Nao foi possivel iniciar Vulkan/Qt RHI: {exc}")
        return False


def main() -> None:
    import secrets
    parser = argparse.ArgumentParser(description="Simulador planetario de placas tectonicas.")
    parser.add_argument("--cpu", action="store_true", help="forca o renderizador Matplotlib/CPU")
    parser.add_argument("--gpu", action="store_true", help="forca renderizador acelerado; prefere Vulkan")
    parser.add_argument("--vulkan", action="store_true", help="forca renderizador Vulkan via Qt Quick/QRhi")
    parser.add_argument("--opengl", action="store_true", help="alias legado para o renderizador Qt")
    args = parser.parse_args()

    # Iniciar com uma semente aleatoria a cada execucao
    random_seed = secrets.randbelow(2_147_483_647)
    config = AppConfig(seed=random_seed)
    display_available = bool(os.environ.get("DISPLAY") or sys.platform.startswith(("win", "darwin")))
    # Vulkan/Qt Quick pode ficar instavel em alguns drivers. Ele continua
    # disponivel, mas o padrao automatico usa a janela Qt/QPainter, que tem
    # comportamento mais previsivel para a simulacao em tempo real.
    wants_vulkan = args.vulkan or args.gpu
    wants_opengl = args.opengl or (not args.cpu and not args.vulkan and not args.gpu and display_available)

    if wants_vulkan and run_vulkan_app(config):
        return

    if (wants_opengl or (not args.cpu and display_available)) and run_gpu_app(config):
        return

    app = TectonicPlanetApp(config)
    app.run()


if __name__ == "__main__":
    main()
