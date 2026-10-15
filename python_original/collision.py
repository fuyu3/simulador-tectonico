import numpy as np
from typing import List, Tuple, Optional
from enum import Enum
from plate import Plate

class CollisionType(Enum):
    """Tipos de colisão entre placas tectônicas"""
    CONVERGENTE = "convergente"  # Placas se chocam
    DIVERGENTE = "divergente"     # Placas se afastam
    TRANSFORMANTE = "transformante"  # Placas deslizam uma sobre a outra
    NENHUMA = "nenhuma"

class Collision:
    """Simula colisões entre placas tectônicas"""

    @staticmethod
    def get_displacement(
        plate1: Plate,
        plate2: Plate,
        domain_size: Optional[Tuple[float, float]] = None,
    ) -> np.ndarray:
        """
        Retorna o vetor de plate1 para plate2.

        Quando o simulador usa wrapping toroidal, a menor imagem periódica é a
        distância correta: placas perto de bordas opostas podem estar vizinhas.
        """
        displacement = plate2.center - plate1.center

        if domain_size is None:
            return displacement

        width, height = domain_size
        if width > 0:
            displacement[0] -= np.round(displacement[0] / width) * width
        if height > 0:
            displacement[1] -= np.round(displacement[1] / height) * height

        return displacement
    
    @staticmethod
    def detect_collision(plate1: Plate, plate2: Plate, 
                        threshold: float = 25.0,
                        domain_size: Optional[Tuple[float, float]] = None) -> bool:
        """Detecta se duas placas estão em colisão"""
        dist = np.linalg.norm(Collision.get_displacement(plate1, plate2, domain_size))
        min_distance = plate1.size + plate2.size
        
        return dist <= min_distance + threshold
    
    @staticmethod
    def get_collision_type(
        plate1: Plate,
        plate2: Plate,
        domain_size: Optional[Tuple[float, float]] = None,
        normal_dead_zone: float = 0.005,
        transform_ratio: float = 1.25,
    ) -> CollisionType:
        """Determina o tipo de colisão baseado nas velocidades"""
        rel_velocity = plate2.velocity - plate1.velocity
        direction = Collision.get_displacement(plate1, plate2, domain_size)
        distance = np.linalg.norm(direction)

        if distance < 1e-9 or np.linalg.norm(rel_velocity) < 1e-9:
            return CollisionType.NENHUMA

        direction = direction / distance
        
        # Componente de velocidade relativa na direção entre placas
        normal_velocity = np.dot(rel_velocity, direction)
        
        # Componente tangencial
        tangential_velocity = np.linalg.norm(rel_velocity - normal_velocity * direction)
        
        # As velocidades do simulador estão na faixa de 0.01 a 0.15 km/ano.
        # Um limiar absoluto de 0.5 km/ano classificava tudo como transformante.
        if tangential_velocity > abs(normal_velocity) * transform_ratio:
            return CollisionType.TRANSFORMANTE
        if abs(normal_velocity) < normal_dead_zone and tangential_velocity > normal_dead_zone:
            return CollisionType.TRANSFORMANTE
        if normal_velocity < 0:  # Se aproximando
            return CollisionType.CONVERGENTE
        return CollisionType.DIVERGENTE
    
    @staticmethod
    def resolve_collision(plate1: Plate, plate2: Plate, 
                         collision_type: CollisionType, dt: float,
                         domain_size: Optional[Tuple[float, float]] = None,
                         record: bool = True):
        """Resolve colisão e atualiza velocidades das placas"""
        
        if collision_type == CollisionType.NENHUMA:
            return {
                'pre_energy': 0.0,
                'post_energy': 0.0,
                'dissipated_energy': 0.0,
                'normal_velocity': 0.0,
                'tangential_velocity': 0.0,
            }
        
        # Calcular direção entre placas
        direction = Collision.get_displacement(plate1, plate2, domain_size)
        dist = np.linalg.norm(direction)
        
        if dist < 1e-6:
            return {
                'pre_energy': 0.0,
                'post_energy': 0.0,
                'dissipated_energy': 0.0,
                'normal_velocity': 0.0,
                'tangential_velocity': 0.0,
            }
        
        direction = direction / dist
        
        # Massas das placas influenciam a resposta
        mass1 = plate1.get_mass()
        mass2 = plate2.get_mass()
        total_mass = mass1 + mass2
        inv_mass1 = 1.0 / mass1
        inv_mass2 = 1.0 / mass2
        inv_mass_sum = inv_mass1 + inv_mass2

        rel_velocity = plate2.velocity - plate1.velocity
        normal_velocity = np.dot(rel_velocity, direction)
        tangential = rel_velocity - normal_velocity * direction
        tangential_speed = np.linalg.norm(tangential)
        pre_energy = CollisionPhysics.calculate_energy_release(plate1, plate2)

        Collision._separate_overlap(plate1, plate2, direction, dist, mass1, mass2)
        
        if collision_type == CollisionType.CONVERGENTE:
            # Colisão frontal - placas se deformam e formam cadeias montanhosas
            if normal_velocity < 0:
                restitution = 0.05
                impulse_magnitude = -(1 + restitution) * normal_velocity / inv_mass_sum
                impulse = impulse_magnitude * direction

                plate1.velocity -= impulse * inv_mass1
                plate2.velocity += impulse * inv_mass2

                if tangential_speed > 1e-9:
                    tangent_unit = tangential / tangential_speed
                    friction_magnitude = min(0.25 * impulse_magnitude,
                                             tangential_speed / inv_mass_sum)
                    friction_impulse = -friction_magnitude * tangent_unit
                    plate1.velocity -= friction_impulse * inv_mass1
                    plate2.velocity += friction_impulse * inv_mass2
            
            # Aumentar espessura (crustal thickening)
            compression = max(0.0, -normal_velocity)
            thickening = 1.0 + min(0.01, max(0.001, compression * dt * 0.05))
            plate1.thickness = min(300.0, plate1.thickness * thickening)
            plate2.thickness = min(300.0, plate2.thickness * thickening)
            plate1.strain += compression * dt
            plate2.strain += compression * dt
        
        elif collision_type == CollisionType.TRANSFORMANTE:
            # Colisão transformante - placas deslizam uma sobre a outra
            if tangential_speed > 1e-9:
                damping = min(0.25, 0.08 + 0.12 * dt)
                friction_impulse = -damping * tangential / inv_mass_sum
                plate1.velocity -= friction_impulse * inv_mass1
                plate2.velocity += friction_impulse * inv_mass2

                strain_gain = min(0.02, tangential_speed * dt * 0.4)
                plate1.strain += strain_gain
                plate2.strain += strain_gain

        elif collision_type == CollisionType.DIVERGENTE:
            # Zonas divergentes mantêm separação e afinam a crosta lentamente.
            extension = max(0.0, normal_velocity)
            ridge_push = min(0.01, max(0.001, extension * 0.05))
            plate1.velocity -= direction * ridge_push * (mass2 / total_mass)
            plate2.velocity += direction * ridge_push * (mass1 / total_mass)

            thinning = 1.0 - min(0.005, extension * dt * 0.03)
            plate1.thickness = max(20.0, plate1.thickness * thinning)
            plate2.thickness = max(20.0, plate2.thickness * thinning)
            plate1.strain += extension * dt * 0.5
            plate2.strain += extension * dt * 0.5

        if record:
            Collision.record_collision(plate1, plate2, collision_type)

        post_energy = CollisionPhysics.calculate_energy_release(plate1, plate2)
        return {
            'pre_energy': pre_energy,
            'post_energy': post_energy,
            'dissipated_energy': max(0.0, pre_energy - post_energy),
            'normal_velocity': normal_velocity,
            'tangential_velocity': tangential_speed,
        }

    @staticmethod
    def _separate_overlap(plate1: Plate, plate2: Plate, direction: np.ndarray,
                          distance: float, mass1: float, mass2: float):
        """Corrige interpenetração para evitar contatos grudados por muitos passos"""
        penetration = plate1.size + plate2.size - distance
        if penetration <= 0:
            return

        total_mass = mass1 + mass2
        correction = direction * penetration * 0.35
        plate1.center -= correction * (mass2 / total_mass)
        plate2.center += correction * (mass1 / total_mass)
        plate1.refresh_geometry()
        plate2.refresh_geometry()

    @staticmethod
    def record_collision(plate1: Plate, plate2: Plate, collision_type: CollisionType,
                         time: Optional[float] = None, energy: Optional[float] = None):
        """Registra um evento de colisão no histórico das duas placas"""
        base_event1 = {
            'type': collision_type.value,
            'age': plate1.age,
            'with': plate2.plate_id,
        }
        base_event2 = {
            'type': collision_type.value,
            'age': plate2.age,
            'with': plate1.plate_id,
        }

        if time is not None:
            base_event1['time'] = time
            base_event2['time'] = time
        if energy is not None:
            base_event1['energy'] = energy
            base_event2['energy'] = energy

        plate1.collisions.append(base_event1)
        plate2.collisions.append(base_event2)

class CollisionPhysics:
    """Física adicional para colisões realistas"""
    
    @staticmethod
    def calculate_stress(
        plate: Plate,
        collision_plates: List[Plate],
        domain_size: Optional[Tuple[float, float]] = None,
    ) -> float:
        """Calcula stress acumulado na placa"""
        stress = 0.0
        for other_plate in collision_plates:
            if Collision.detect_collision(plate, other_plate, domain_size=domain_size):
                rel_velocity = other_plate.velocity - plate.velocity
                stress += np.linalg.norm(rel_velocity) * other_plate.get_mass()
        
        return stress
    
    @staticmethod
    def calculate_energy_release(plate1: Plate, plate2: Plate) -> float:
        """Calcula energia liberada na colisão (em unidades relativas)"""
        rel_velocity = plate2.velocity - plate1.velocity
        mass1 = plate1.get_mass()
        mass2 = plate2.get_mass()
        total_mass = mass1 + mass2

        if total_mass <= 0:
            return 0.0

        reduced_mass = (mass1 * mass2) / total_mass
        
        kinetic_energy = 0.5 * reduced_mass * np.dot(rel_velocity, rel_velocity)
        return max(0, kinetic_energy)
