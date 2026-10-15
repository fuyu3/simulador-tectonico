#!/usr/bin/env python3
"""
Script de exemplo - Simulação Rápida de Placas Tectônicas
Demonstra a simulação sem interface interativa
"""

from simulator import TectonicSimulator
from visualization import TectonicVisualizer, DetailedAnalysis
import numpy as np

def example_basic_simulation():
    """Exemplo básico de simulação"""
    print("\n" + "="*60)
    print("EXEMPLO 1: Simulação Básica")
    print("="*60)
    
    # Criar simulador com 6 placas
    simulator = TectonicSimulator(
        width=1000,
        height=1000,
        num_plates=6,
        dt=0.1,
        seed=42
    )
    
    print("\n[Inicial] Placas geradas:")
    for plate in simulator.plates:
        print(f"  Placa {plate.plate_id}: centro={plate.center}, "
              f"vel={np.linalg.norm(plate.velocity):.4f} km/ano")
    
    # Executar 500 passos
    print("\n[Simulando] 500 passos...")
    for i in range(500):
        simulator.step()
        if (i + 1) % 100 == 0:
            print(f"  {i + 1}/500 passos")
    
    # Estatísticas
    stats = simulator.get_statistics()
    print(f"\n[Resultado]")
    print(f"  Total de colisões: {stats['total_collisions']}")
    print(f"  - Convergentes: {stats['convergent']}")
    print(f"  - Transformantes: {stats['transform']}")
    print(f"  - Divergentes: {stats['divergent']}")
    print(f"  Contatos ativos: {stats['active_contacts']}")
    print(f"  Energia liberada acumulada: {stats['total_energy']:.2e}")
    print(f"  Tempo simulado: {stats['time']:.1f} anos")
    
    return simulator

def example_plate_analysis(simulator):
    """Exemplo de análise de placa específica"""
    print("\n" + "="*60)
    print("EXEMPLO 2: Análise de Placa Específica")
    print("="*60)
    
    # Analisar placa 0
    DetailedAnalysis.print_plate_analysis(simulator, 0)

def example_visualization(simulator):
    """Exemplo de visualização"""
    print("\n" + "="*60)
    print("EXEMPLO 3: Visualização")
    print("="*60)
    
    print("\nCriando visualização...")
    visualizer = TectonicVisualizer(simulator, figsize=(14, 8))
    visualizer.update_visualization()
    
    print("Mostrando gráfico (feche a janela para continuar)...")
    visualizer.show()

def example_simulation_summary(simulator):
    """Exemplo de resumo de simulação"""
    print("\n" + "="*60)
    print("EXEMPLO 4: Resumo Completo")
    print("="*60)
    
    DetailedAnalysis.print_simulation_summary(simulator)

def example_animated_simulation():
    """Exemplo de simulação animada"""
    print("\n" + "="*60)
    print("EXEMPLO 5: Simulação Animada")
    print("="*60)
    
    simulator = TectonicSimulator(
        width=1000,
        height=1000,
        num_plates=8,
        dt=0.1,
        seed=7
    )
    
    visualizer = TectonicVisualizer(simulator, figsize=(14, 10))
    
    print("\nGerando animação com 300 frames...")
    print("(Observe as colisões e mudanças na configuração das placas)")
    
    anim = visualizer.create_animation(num_frames=300, interval=100)
    
    print("Mostrando animação...")
    visualizer.show()
    
    DetailedAnalysis.print_simulation_summary(simulator)
    
    return simulator

def example_collision_analysis(simulator):
    """Analisa todos os eventos de colisão"""
    print("\n" + "="*60)
    print("EXEMPLO 6: Análise de Colisões")
    print("="*60)
    
    if not simulator.collision_events:
        print("\nNenhuma colisão registrada nesta simulação.")
        return
    
    print(f"\nTotal de eventos de colisão: {len(simulator.collision_events)}\n")
    
    # Agrupar por tipo
    by_type = {}
    for event in simulator.collision_events:
        ctype = event['type']
        if ctype not in by_type:
            by_type[ctype] = []
        by_type[ctype].append(event)
    
    # Mostrar resumo por tipo
    for ctype, events in sorted(by_type.items()):
        print(f"{ctype.upper()}: {len(events)} eventos")
        
        # Mostrar alguns eventos
        for i, event in enumerate(events[:3]):  # Primeiros 3
            print(f"  [{i+1}] Tempo: {event['time']:.1f} anos, "
                  f"Placas: {event['plate1']} ↔ {event['plate2']}, "
                  f"Energia: {event['energy']:.2e}")
        
        if len(events) > 3:
            print(f"  ... e mais {len(events) - 3} eventos")
        print()

def main():
    """Executa todos os exemplos"""
    print("\n" + "="*70)
    print(" EXEMPLOS DE USO - SIMULADOR DE PLACAS TECTÔNICAS")
    print("="*70)
    
    print("\nEscolha um exemplo para executar:")
    print("1 - Simulação básica (sem animação)")
    print("2 - Análise de placa específica")
    print("3 - Visualização estática")
    print("4 - Resumo completo da simulação")
    print("5 - Simulação animada (recomendado!)")
    print("6 - Análise detalhada de colisões")
    print("0 - Executar todos os exemplos")
    print("-" * 70)
    
    choice = input("\nDigite sua escolha (0-6): ").strip()
    
    if choice in ['1', '0']:
        simulator = example_basic_simulation()
        
        if choice == '1':
            return
    
    if choice in ['2', '0']:
        if 'simulator' not in locals():
            simulator = example_basic_simulation()
        example_plate_analysis(simulator)
        
        if choice == '2':
            return
    
    if choice in ['3', '0']:
        if 'simulator' not in locals():
            simulator = example_basic_simulation()
        example_visualization(simulator)
        
        if choice == '3':
            return
    
    if choice in ['4', '0']:
        if 'simulator' not in locals():
            simulator = example_basic_simulation()
        example_simulation_summary(simulator)
        
        if choice == '4':
            return
    
    if choice in ['5', '0']:
        simulator = example_animated_simulation()
        
        if choice == '5':
            return
    
    if choice in ['6', '0']:
        if 'simulator' not in locals():
            simulator = example_basic_simulation()
        example_collision_analysis(simulator)
        
        if choice == '6':
            return
    
    print("\n" + "="*70)
    print("Exemplos concluídos! Execute 'python main.py' para interface completa.")
    print("="*70 + "\n")

if __name__ == "__main__":
    main()
