import numpy as np
from typing import Dict, List, Optional, Tuple
from plate import Plate
from collision import Collision, CollisionType

class TectonicSimulator:
    """Simulador de placas tectônicas"""
    
    def __init__(self, width: float = 1000, height: float = 1000, 
                 num_plates: int = 8, dt: float = 0.1,
                 seed: Optional[int] = None,
                 collision_threshold: float = 25.0):
        """
        Inicializa o simulador
        
        Args:
            width: Largura do mapa em km
            height: Altura do mapa em km
            num_plates: Número de placas tectônicas
            dt: Intervalo de tempo (anos)
            seed: Semente opcional para simulações reprodutíveis
            collision_threshold: Margem de contato entre placas (km)
        """
        if width <= 0 or height <= 0:
            raise ValueError("width e height devem ser positivos")
        if num_plates < 1:
            raise ValueError("num_plates deve ser maior que zero")
        if dt <= 0:
            raise ValueError("dt deve ser positivo")
        if collision_threshold < 0:
            raise ValueError("collision_threshold não pode ser negativo")

        self.width = width
        self.height = height
        self.dt = dt
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        self.collision_threshold = collision_threshold
        self.time = 0
        self.step_count = 0
        self.total_energy_released = 0.0
        self.contact_steps = 0
        
        self.plates: List[Plate] = []
        self.collision_events = []
        self._active_collision_types: Dict[Tuple[int, int], str] = {}
        
        self._generate_plates(num_plates)
    
    def _generate_plates(self, num_plates: int):
        """Gera placas tectônicas aleatórias"""
        min_dimension = min(self.width, self.height)
        min_size = max(15.0, min(50.0, min_dimension * 0.05))
        max_size = max(min_size + 1.0, min(150.0, min_dimension * 0.16))

        for i in range(num_plates):
            size = self.rng.uniform(min_size, max_size)
            center = self._choose_plate_center(size)

            # Velocidade aleatória (escala educacional em km/ano)
            speed = self.rng.uniform(0.01, 0.15)
            angle = self.rng.uniform(0, 2 * np.pi)
            velocity = speed * np.array([np.cos(angle), np.sin(angle)])
            
            plate = Plate(i, center, size, velocity, rng=self.rng)
            self.plates.append(plate)

    def _choose_plate_center(self, size: float) -> np.ndarray:
        """Escolhe um centro tentando evitar sobreposição inicial extrema"""
        margin_x = min(max(size, 1.0), self.width / 2)
        margin_y = min(max(size, 1.0), self.height / 2)
        best_center = None
        best_clearance = -np.inf

        for _ in range(120):
            center = np.array([
                self.rng.uniform(margin_x, max(margin_x, self.width - margin_x)),
                self.rng.uniform(margin_y, max(margin_y, self.height - margin_y)),
            ])

            if not self.plates:
                return center

            clearance = min(
                np.linalg.norm(self._periodic_displacement(center, other.center)) -
                (size + other.size)
                for other in self.plates
            )

            if clearance > best_clearance:
                best_center = center
                best_clearance = clearance

            if clearance > self.collision_threshold:
                return center

        return best_center

    def _periodic_displacement(self, point1: np.ndarray, point2: np.ndarray) -> np.ndarray:
        """Calcula deslocamento mínimo entre dois pontos no domínio toroidal"""
        displacement = point2 - point1
        displacement[0] -= np.round(displacement[0] / self.width) * self.width
        displacement[1] -= np.round(displacement[1] / self.height) * self.height
        return displacement
    
    def step(self):
        """Executa um passo da simulação"""
        # 1. Atualizar posições
        for plate in self.plates:
            plate.update_position(self.dt)
        
        # 2. Detectar e resolver colisões
        self._handle_collisions()
        
        # 3. Aplicar forças ambientais
        self._apply_mantle_drag()
        
        # 4. Manter placas dentro do mapa (com wrapping)
        self._apply_boundary_conditions()
        
        self.time += self.dt
        self.step_count += 1
    
    def _handle_collisions(self):
        """Detecta e resolve colisões entre placas"""
        # Broad phase - verificar quais placas podem colidir
        domain_size = (self.width, self.height)
        next_active_collision_types = {}

        for i in range(len(self.plates)):
            for j in range(i + 1, len(self.plates)):
                plate1 = self.plates[i]
                plate2 = self.plates[j]
                
                if Collision.detect_collision(
                    plate1,
                    plate2,
                    threshold=self.collision_threshold,
                    domain_size=domain_size
                ):
                    collision_type = Collision.get_collision_type(
                        plate1,
                        plate2,
                        domain_size=domain_size
                    )
                    
                    # Resolver colisão
                    result = Collision.resolve_collision(
                        plate1,
                        plate2,
                        collision_type,
                        self.dt,
                        domain_size=domain_size,
                        record=False
                    )

                    if collision_type == CollisionType.NENHUMA:
                        continue

                    pair = (plate1.plate_id, plate2.plate_id)
                    next_active_collision_types[pair] = collision_type.value
                    self.contact_steps += 1
                    self.total_energy_released += result['dissipated_energy']

                    # Registrar evento apenas quando um contato começa ou muda de tipo.
                    if self._active_collision_types.get(pair) != collision_type.value:
                        event = {
                            'time': self.time,
                            'step': self.step_count,
                            'plate1': plate1.plate_id,
                            'plate2': plate2.plate_id,
                            'type': collision_type.value,
                            'energy': result['dissipated_energy'],
                            'normal_velocity': result['normal_velocity'],
                            'tangential_velocity': result['tangential_velocity']
                        }
                        self.collision_events.append(event)
                        Collision.record_collision(
                            plate1,
                            plate2,
                            collision_type,
                            time=self.time,
                            energy=result['dissipated_energy']
                        )

        self._active_collision_types = next_active_collision_types
    
    def _apply_mantle_drag(self):
        """Aplica arrasto do manto às placas"""
        friction_coefficient = 0.02  # Coeficiente de fricção
        rotational_drag = 0.08
        
        for plate in self.plates:
            # Solução estável de v(t+dt) = v(t) * exp(-alpha*dt)
            plate.velocity *= np.exp(-friction_coefficient * self.dt)
            
            # Reduzir rotação
            plate.angular_velocity *= np.exp(-rotational_drag * self.dt)
    
    def _apply_boundary_conditions(self):
        """Aplicar condições de contorno"""
        for plate in self.plates:
            # Wrapping toroidal (superfície periódica 2D)
            plate.center[0] %= self.width
            plate.center[1] %= self.height
            plate.refresh_geometry()
    
    def get_statistics(self):
        """Retorna estatísticas da simulação"""
        total_collisions = len(self.collision_events)
        convergent = sum(1 for e in self.collision_events if e['type'] == 'convergente')
        transform = sum(1 for e in self.collision_events if e['type'] == 'transformante')
        divergent = sum(1 for e in self.collision_events if e['type'] == 'divergente')
        
        avg_velocity = np.mean([np.linalg.norm(p.velocity) for p in self.plates])
        kinetic_energy = sum(
            0.5 * plate.get_mass() * np.dot(plate.velocity, plate.velocity)
            for plate in self.plates
        )
        
        return {
            'time': self.time,
            'step': self.step_count,
            'total_collisions': total_collisions,
            'convergent': convergent,
            'transform': transform,
            'divergent': divergent,
            'avg_velocity': avg_velocity,
            'total_energy': self.total_energy_released,
            'kinetic_energy': kinetic_energy,
            'active_contacts': len(self._active_collision_types),
            'contact_steps': self.contact_steps,
            'num_plates': len(self.plates)
        }
    
    def get_plate_info(self, plate_id: int):
        """Retorna informações detalhadas de uma placa"""
        for plate in self.plates:
            if plate.plate_id == plate_id:
                return {
                    'id': plate.plate_id,
                    'center': plate.center.copy(),
                    'velocity': plate.velocity.copy(),
                    'size': plate.size,
                    'thickness': plate.thickness,
                    'density': plate.density,
                    'rotation': plate.rotation,
                    'angular_velocity': plate.angular_velocity,
                    'age': plate.age,
                    'area': plate.get_area(),
                    'mass': plate.get_mass(),
                    'strain': plate.strain,
                    'collisions': plate.collisions.copy()
                }
        return None
