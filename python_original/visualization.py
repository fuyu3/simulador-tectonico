import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib.animation import FuncAnimation
from simulator import TectonicSimulator

class TectonicVisualizer:
    """Visualiza a simulação de placas tectônicas"""
    
    def __init__(self, simulator: TectonicSimulator, figsize=(14, 10)):
        self.simulator = simulator
        
        # Cores para diferentes tipos de colisão
        self.colors = {
            'convergente': '#FF6B6B',
            'transformante': '#FFD93D',
            'divergente': '#6BCF7F',
            'normal': '#4ECDC4'
        }
        
        # Configurar figura
        self.fig = plt.figure(figsize=figsize)
        
        # Main plot
        self.ax_main = plt.subplot(2, 2, (1, 2))
        
        # Stats plots
        self.ax_stats = plt.subplot(2, 2, 3)
        self.ax_energy = plt.subplot(2, 2, 4)
        
        # Histórico
        self.time_history = []
        self.collision_history = []
        self.energy_history = []
        
        # Animação
        self.anim = None
        
        plt.tight_layout()
    
    def update_visualization(self):
        """Atualiza a visualização"""
        self._plot_main()
        self._plot_stats()
        self._plot_energy()
    
    def _plot_main(self):
        """Plota o mapa principal com as placas"""
        self.ax_main.clear()
        
        # Fundo
        self.ax_main.set_xlim(0, self.simulator.width)
        self.ax_main.set_ylim(0, self.simulator.height)
        self.ax_main.set_aspect('equal')
        self.ax_main.set_facecolor('#E8F4F8')
        
        # Plotar cada placa
        for plate in self.simulator.plates:
            # Determinar cor baseado em colisões recentes
            collision_type = self._get_recent_collision_type(plate)
            color = self.colors.get(collision_type, self.colors['normal'])
            
            # Plotar a placa e cópias periódicas quando cruza a borda do mapa
            for vertices in self._iter_visible_vertices(plate):
                polygon = patches.Polygon(vertices, closed=True, 
                                         edgecolor='darkblue', facecolor=color, 
                                         alpha=0.7, linewidth=2)
                self.ax_main.add_patch(polygon)
            
            # Plotar centro
            self.ax_main.plot(plate.center[0], plate.center[1], 'k.', 
                            markersize=8, label=f'P{plate.plate_id}')
            
            # Plotar vetor velocidade
            scale = 100
            self.ax_main.arrow(plate.center[0], plate.center[1],
                             plate.velocity[0] * scale,
                             plate.velocity[1] * scale,
                             head_width=10, head_length=5, 
                             fc='black', ec='black', alpha=0.6)
        
        # Labels e títulos
        self.ax_main.set_xlabel('Distância (km)', fontsize=10)
        self.ax_main.set_ylabel('Distância (km)', fontsize=10)
        self.ax_main.set_title(f'Simulador de Placas Tectônicas - Tempo: {self.simulator.time:.1f} anos', 
                              fontsize=12, fontweight='bold')
        self.ax_main.grid(True, alpha=0.3)
        
        # Legenda
        stats = self.simulator.get_statistics()
        legend_text = f"""
Placas: {stats['num_plates']}
Eventos: {stats['total_collisions']}
Contatos ativos: {stats['active_contacts']}
  • Convergentes: {stats['convergent']}
  • Transformantes: {stats['transform']}
  • Divergentes: {stats['divergent']}
Vel. média: {stats['avg_velocity']:.4f} km/ano
Energia liberada: {stats['total_energy']:.2e}
        """
        self.ax_main.text(0.02, 0.98, legend_text, transform=self.ax_main.transAxes,
                         verticalalignment='top', fontsize=9, 
                         bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8),
                         family='monospace')

    def _iter_visible_vertices(self, plate):
        """Gera polígonos visíveis para placas que cruzam bordas periódicas"""
        vertices = plate.vertices
        x_offsets = [0]
        y_offsets = [0]

        if vertices[:, 0].min() < 0:
            x_offsets.append(self.simulator.width)
        if vertices[:, 0].max() > self.simulator.width:
            x_offsets.append(-self.simulator.width)
        if vertices[:, 1].min() < 0:
            y_offsets.append(self.simulator.height)
        if vertices[:, 1].max() > self.simulator.height:
            y_offsets.append(-self.simulator.height)

        for dx in x_offsets:
            for dy in y_offsets:
                yield vertices + np.array([dx, dy])
    
    def _plot_stats(self):
        """Plota estatísticas ao longo do tempo"""
        self.ax_stats.clear()
        
        if len(self.time_history) > 0:
            self.ax_stats.plot(self.time_history, self.collision_history, 
                             'b-', linewidth=2, label='Total de Colisões')
            self.ax_stats.set_xlabel('Tempo (anos)', fontsize=10)
            self.ax_stats.set_ylabel('Número de Colisões', fontsize=10)
            self.ax_stats.set_title('Histórico de Colisões', fontsize=11, fontweight='bold')
            self.ax_stats.grid(True, alpha=0.3)
            self.ax_stats.legend()
        else:
            self.ax_stats.text(0.5, 0.5, 'Coletando dados...', 
                             ha='center', va='center', transform=self.ax_stats.transAxes)
    
    def _plot_energy(self):
        """Plota energia liberada ao longo do tempo"""
        self.ax_energy.clear()
        
        if len(self.time_history) > 0:
            self.ax_energy.plot(self.time_history, self.energy_history, 
                              'r-', linewidth=2, label='Energia Total')
            self.ax_energy.fill_between(self.time_history, self.energy_history, 
                                       alpha=0.3, color='red')
            self.ax_energy.set_xlabel('Tempo (anos)', fontsize=10)
            self.ax_energy.set_ylabel('Energia (unidades)', fontsize=10)
            self.ax_energy.set_title('Energia Acumulada', fontsize=11, fontweight='bold')
            self.ax_energy.grid(True, alpha=0.3)
            self.ax_energy.legend()
        else:
            self.ax_energy.text(0.5, 0.5, 'Coletando dados...', 
                              ha='center', va='center', transform=self.ax_energy.transAxes)
    
    def _get_recent_collision_type(self, plate):
        """Retorna o tipo de colisão mais recente da placa"""
        if plate.collisions:
            last_collision = plate.collisions[-1]
            collision_time = last_collision.get('time', last_collision.get('age', 0.0))
            if self.simulator.time - collision_time <= 5.0:
                return last_collision['type']
        return 'normal'
    
    def update_history(self):
        """Atualiza histórico de dados"""
        stats = self.simulator.get_statistics()
        self.time_history.append(stats['time'])
        self.collision_history.append(stats['total_collisions'])
        self.energy_history.append(stats['total_energy'])
    
    def create_animation(self, num_frames=500, interval=100):
        """Cria animação da simulação"""
        
        def animate(frame):
            # Executar passos
            for _ in range(5):  # 5 passos por frame
                self.simulator.step()
            
            self.update_history()
            self.update_visualization()
            
            return self.ax_main, self.ax_stats, self.ax_energy
        
        self.anim = FuncAnimation(self.fig, animate, frames=num_frames, 
                                  interval=interval, blit=False, repeat=True)
        return self.anim
    
    def show(self):
        """Mostra a visualização"""
        plt.show()
    
    def save_frame(self, filename: str):
        """Salva o frame atual"""
        self.fig.savefig(filename, dpi=150, bbox_inches='tight')
        print(f"Frame salvo em: {filename}")

class DetailedAnalysis:
    """Análise detalhada de um prato tectônico"""
    
    @staticmethod
    def print_plate_analysis(simulator: TectonicSimulator, plate_id: int):
        """Imprime análise detalhada de uma placa"""
        info = simulator.get_plate_info(plate_id)
        
        if not info:
            print(f"Placa {plate_id} não encontrada!")
            return
        
        print(f"\n{'='*60}")
        print(f"ANÁLISE DETALHADA - PLACA {plate_id}")
        print(f"{'='*60}")
        print(f"Centro: {info['center']}")
        print(f"Velocidade: {info['velocity']} km/ano")
        print(f"  • Magnitude: {np.linalg.norm(info['velocity']):.6f} km/ano")
        print(f"Tamanho: {info['size']:.2f} km")
        print(f"Área: {info['area']:.2f} km²")
        print(f"Espessura: {info['thickness']:.2f} km")
        print(f"Densidade: {info['density']:.2f} g/cm³")
        print(f"Massa: {info['mass']:.2e} (unidades relativas)")
        print(f"Rotação: {info['rotation']:.2f}°")
        print(f"Vel. angular: {info['angular_velocity']:.4f}°/ano")
        print(f"Deformação acumulada: {info['strain']:.4f}")
        print(f"Idade na simulação: {info['age']:.2f} anos")
        print(f"\nColisões registradas: {len(info['collisions'])}")
        
        # Contar tipos de colisão
        collision_types = {}
        for collision in info['collisions']:
            ctype = collision['type']
            collision_types[ctype] = collision_types.get(ctype, 0) + 1
        
        for ctype, count in collision_types.items():
            print(f"  • {ctype}: {count}")
        
        print(f"{'='*60}\n")
    
    @staticmethod
    def print_simulation_summary(simulator: TectonicSimulator):
        """Imprime resumo da simulação"""
        stats = simulator.get_statistics()
        
        print(f"\n{'='*60}")
        print(f"RESUMO DA SIMULAÇÃO")
        print(f"{'='*60}")
        print(f"Tempo simulado: {stats['time']:.2f} anos")
        print(f"Passos: {stats['step']}")
        print(f"Placas: {stats['num_plates']}")
        print(f"\nEventos de Colisão:")
        print(f"  • Total: {stats['total_collisions']}")
        print(f"  • Convergentes: {stats['convergent']}")
        print(f"  • Transformantes: {stats['transform']}")
        print(f"  • Divergentes: {stats['divergent']}")
        print(f"  • Contatos ativos: {stats['active_contacts']}")
        print(f"  • Passos em contato: {stats['contact_steps']}")
        print(f"\nVelocidade média: {stats['avg_velocity']:.6f} km/ano")
        print(f"Energia liberada acumulada: {stats['total_energy']:.2e}")
        print(f"Energia cinética atual: {stats['kinetic_energy']:.2e}")
        print(f"{'='*60}\n")
