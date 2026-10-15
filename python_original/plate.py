import numpy as np
from typing import Optional, Tuple

class Plate:
    """Representa uma placa tectônica"""
    
    def __init__(
        self,
        plate_id: int,
        center: np.ndarray,
        size: float,
        velocity: np.ndarray,
        rng: Optional[np.random.Generator] = None,
    ):
        self.plate_id = plate_id
        self.rng = rng if rng is not None else np.random.default_rng()
        self.center = np.array(center, dtype=float)
        self.size = float(size)
        self.velocity = np.array(velocity, dtype=float)  # km/ano
        self.density = self.rng.uniform(2.7, 3.3)  # g/cm³
        self.thickness = self.rng.uniform(50, 200)  # km
        self.rotation = self.rng.uniform(0, 360)  # graus
        self.angular_velocity = self.rng.uniform(-0.5, 0.5)  # graus/ano
        self.strain = 0.0  # deformação acumulada em zonas de contato
        
        # Forma base em coordenadas locais. Guardar a forma local evita que
        # os vértices "derivem" quando a placa translada e rotaciona.
        self._local_vertices = self._generate_local_vertices()
        self.vertices = self._calculate_vertices()
        
        # Histórico de colisões
        self.collisions = []
        self.age = 0  # anos de simulação
        
    def _generate_local_vertices(self, num_points: int = 8) -> np.ndarray:
        """Gera vértices aleatórios em torno da origem local da placa"""
        angles = np.sort(self.rng.uniform(0, 2 * np.pi, num_points))
        radii = self.rng.uniform(self.size * 0.7, self.size, num_points)
        
        vertices = np.zeros((num_points, 2))
        for i, (angle, radius) in enumerate(zip(angles, radii)):
            vertices[i] = [radius * np.cos(angle), radius * np.sin(angle)]
        
        return vertices

    def _calculate_vertices(self) -> np.ndarray:
        """Calcula vértices globais a partir da forma local e da rotação"""
        rad = np.radians(self.rotation)
        cos_r, sin_r = np.cos(rad), np.sin(rad)
        rotation_matrix = np.array([[cos_r, -sin_r], [sin_r, cos_r]])

        return self._local_vertices @ rotation_matrix.T + self.center
    
    def update_position(self, dt: float):
        """Atualiza posição e rotação da placa"""
        # Movimento linear
        self.center += self.velocity * dt
        
        # Rotação
        self.rotation = (self.rotation + self.angular_velocity * dt) % 360
        
        # Atualizar vértices baseado na nova posição e rotação
        self.refresh_geometry()
        
        self.age += dt
    
    def refresh_geometry(self):
        """Recalcula a geometria global sem alterar a forma local"""
        self.vertices = self._calculate_vertices()

    def scale_shape(self, factor: float):
        """Escala suavemente a forma da placa preservando sua geometria"""
        self._local_vertices *= factor
        self.size *= factor
        self.refresh_geometry()

    def get_area(self) -> float:
        """Calcula a área do polígono local pelo método do cadarço"""
        x = self._local_vertices[:, 0]
        y = self._local_vertices[:, 1]
        area = 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        return max(area, 1e-6)
    
    def get_boundary_box(self) -> Tuple[float, float, float, float]:
        """Retorna bounding box (xmin, xmax, ymin, ymax)"""
        return (self.vertices[:, 0].min(), self.vertices[:, 0].max(),
                self.vertices[:, 1].min(), self.vertices[:, 1].max())
    
    def get_mass(self) -> float:
        """Calcula massa da placa (em unidades relativas)"""
        return self.get_area() * self.density * self.thickness
    
    def __repr__(self):
        return f"Plate({self.plate_id}, center={self.center}, velocity={self.velocity})"
