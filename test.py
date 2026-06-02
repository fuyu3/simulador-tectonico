#!/usr/bin/env python3
"""Verificação rápida e determinística do simulador."""

import numpy as np

from collision import Collision, CollisionType
from plate import Plate
from simulator import TectonicSimulator


def assert_close(actual, expected, message, tolerance=1e-9):
    if not np.allclose(actual, expected, atol=tolerance, rtol=tolerance):
        raise AssertionError(f"{message}: esperado {expected}, obtido {actual}")


def test_reproducible_generation():
    sim1 = TectonicSimulator(width=1000, height=1000, num_plates=6, dt=0.1, seed=123)
    sim2 = TectonicSimulator(width=1000, height=1000, num_plates=6, dt=0.1, seed=123)

    for plate1, plate2 in zip(sim1.plates, sim2.plates):
        assert_close(plate1.center, plate2.center, "centros devem ser reprodutíveis")
        assert_close(plate1.velocity, plate2.velocity, "velocidades devem ser reprodutíveis")
        assert_close(plate1.vertices, plate2.vertices, "geometrias devem ser reprodutíveis")


def test_collision_classification():
    rng = np.random.default_rng(1)
    plate1 = Plate(1, np.array([0.0, 0.0]), 40.0, np.array([0.10, 0.00]), rng=rng)
    plate2 = Plate(2, np.array([90.0, 0.0]), 40.0, np.array([-0.10, 0.00]), rng=rng)
    assert Collision.get_collision_type(plate1, plate2) == CollisionType.CONVERGENTE

    plate3 = Plate(3, np.array([0.0, 0.0]), 40.0, np.array([-0.10, 0.00]), rng=rng)
    plate4 = Plate(4, np.array([90.0, 0.0]), 40.0, np.array([0.10, 0.00]), rng=rng)
    assert Collision.get_collision_type(plate3, plate4) == CollisionType.DIVERGENTE

    plate5 = Plate(5, np.array([0.0, 0.0]), 40.0, np.array([0.00, 0.10]), rng=rng)
    plate6 = Plate(6, np.array([90.0, 0.0]), 40.0, np.array([0.00, -0.10]), rng=rng)
    assert Collision.get_collision_type(plate5, plate6) == CollisionType.TRANSFORMANTE


def test_plate_geometry_is_stable():
    rng = np.random.default_rng(2)
    plate = Plate(1, np.array([100.0, 120.0]), 80.0, np.array([0.12, -0.04]), rng=rng)
    initial_area = plate.get_area()
    initial_local_distances = np.linalg.norm(plate._local_vertices, axis=1)

    for _ in range(100):
        plate.update_position(0.1)

    assert_close(plate.get_area(), initial_area, "área não deve derivar com movimento")
    assert_close(
        np.linalg.norm(plate._local_vertices, axis=1),
        initial_local_distances,
        "forma local não deve deformar sem colisão",
    )


def test_simulation_runs_and_reports_consistent_stats():
    simulator = TectonicSimulator(width=1000, height=1000, num_plates=8, dt=0.1, seed=99)

    for _ in range(300):
        simulator.step()

    stats = simulator.get_statistics()

    if stats['step'] != 300:
        raise AssertionError(f"passos incorretos: {stats['step']}")
    if not np.isclose(stats['time'], 30.0):
        raise AssertionError(f"tempo incorreto: {stats['time']}")
    if stats['total_collisions'] != stats['convergent'] + stats['transform'] + stats['divergent']:
        raise AssertionError("contagem de colisões por tipo está inconsistente")
    if stats['total_energy'] < 0 or stats['kinetic_energy'] < 0:
        raise AssertionError("energia não pode ser negativa")

    for plate in simulator.plates:
        if not (0 <= plate.center[0] < simulator.width and 0 <= plate.center[1] < simulator.height):
            raise AssertionError(f"placa fora do domínio: {plate}")

    return stats


def main():
    print("\n" + "=" * 60)
    print("TESTE DO SIMULADOR DE PLACAS TECTÔNICAS")
    print("=" * 60)

    checks = [
        ("Geração reprodutível", test_reproducible_generation),
        ("Classificação de colisões", test_collision_classification),
        ("Geometria estável", test_plate_geometry_is_stable),
        ("Simulação integrada", test_simulation_runs_and_reports_consistent_stats),
    ]

    final_stats = None
    for index, (name, check) in enumerate(checks, start=1):
        print(f"\n[{index}/{len(checks)}] {name}...")
        result = check()
        if result is not None:
            final_stats = result
        print("  ✓ OK")

    if final_stats is not None:
        print("\nResumo da simulação integrada:")
        print(f"  - Tempo simulado: {final_stats['time']:.1f} anos")
        print(f"  - Eventos de colisão: {final_stats['total_collisions']}")
        print(f"    • Convergentes: {final_stats['convergent']}")
        print(f"    • Transformantes: {final_stats['transform']}")
        print(f"    • Divergentes: {final_stats['divergent']}")
        print(f"  - Contatos ativos: {final_stats['active_contacts']}")
        print(f"  - Energia liberada acumulada: {final_stats['total_energy']:.2e}")
        print(f"  - Energia cinética atual: {final_stats['kinetic_energy']:.2e}")

    print("\n" + "=" * 60)
    print("✓ TESTE CONCLUÍDO COM SUCESSO!")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
