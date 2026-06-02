# Simulador de Placas Tectônicas 🌍

Um simulador realista e interativo que gera automaticamente placas tectônicas aleatórias e simula colisões de forma realista.

## Características Principais

✨ **Geração Automática**: Cria placas tectônicas com propriedades aleatórias
- Posição, tamanho e forma aleatória
- Velocidades iniciais variadas
- Densidade, espessura e massa calculadas realisticamente
- Semente opcional para repetir exatamente a mesma simulação

⚡ **Física Realista**:
- Movimentos contínuos das placas
- Arrasto do manto mantélico
- Rotação das placas
- Energia cinética acumulada
- Detecção de contato consistente com o wrapping toroidal

💥 **Tipos de Colisão**:
1. **Convergente**: Placas se chocam frontalmente
   - Produz espessamento crustal
   - Simula formação de cadeias montanhosas
   - Velocidades reduzidas

2. **Transformante**: Placas deslizam uma sobre a outra
   - Movimento tangencial
   - Fricção entre placas
   - Deformação lateral

3. **Divergente**: Placas se afastam
   - Movimento de separação
   - Abertura de oceanos

📊 **Visualização Avançada**:
- Mapa interativo com placas coloridas
- Vetores de velocidade
- Histórico de colisões em tempo real
- Gráficos de energia acumulada
- Estatísticas detalhadas

## Requisitos

```bash
Python 3.7+
NumPy
Matplotlib
```

## Instalação

1. Clone ou baixe o projeto
2. Instale as dependências:

```bash
pip install numpy matplotlib
```

## Como Usar

### Modo Interativo

```bash
python main.py
```

Menu de opções:
1. **Executar simulação animada**: Visualização dinâmica em tempo real
2. **Executar simulação rápida**: 1000 passos sem animação (mais rápido)
3. **Analisar placa específica**: Dados detalhados de uma placa
4. **Imprimir resumo**: Estatísticas gerais da simulação
5. **Configurar parâmetros**: Ajustar propriedades da simulação
6. **Sair**: Encerrar o programa

### Modo Script

```python
from simulator import TectonicSimulator
from visualization import TectonicVisualizer

# Criar simulador
sim = TectonicSimulator(width=1000, height=1000, num_plates=8, dt=0.1, seed=42)

# Executar passos
for i in range(100):
    sim.step()

# Visualizar
visualizer = TectonicVisualizer(sim)
visualizer.update_visualization()
visualizer.show()
```

## Parâmetros Configuráveis

| Parâmetro | Descrição | Valor Padrão |
|-----------|-----------|-------------|
| `width` | Largura do mapa (km) | 1000 |
| `height` | Altura do mapa (km) | 1000 |
| `num_plates` | Número de placas | 8 |
| `dt` | Intervalo de tempo (anos) | 0.1 |
| `seed` | Semente opcional para reprodutibilidade | None |
| `collision_threshold` | Margem de contato entre placas (km) | 25 |
| `frames` | Número de frames da animação | 500 |
| `interval` | Intervalo entre frames (ms) | 100 |
| `steps` | Passos da simulação rápida | 1000 |

## Estrutura do Projeto

```
projeto/
├── plate.py           # Classe Plate - representa uma placa tectônica
├── collision.py       # Detecção e simulação de colisões
├── simulator.py       # TectonicSimulator - orquestra a simulação
├── visualization.py   # Visualização e análise de dados
├── main.py           # Interface interativa principal
└── README.md         # Este arquivo
```

## Detalhes Técnicos

### Classe Plate
Representa uma placa tectônica individual com:
- Centro, velocidade, rotação
- Propriedades físicas: densidade, espessura, massa
- Histórico de colisões
- Forma poligonal aleatória

### Simulador (TectonicSimulator)
- Actualiza posições de todas as placas
- Detecta colisões em broad phase
- Resolve colisões com física apropriada
- Aplica forças ambientais (arrasto mantélico)
- Mantém limites do mapa com wrapping toroidal
- Registra eventos quando um contato começa ou muda de tipo

### Colisão (collision.py)
- Detecta proximidade entre placas
- Classifica tipo de colisão baseado em velocidades relativas
- Resolve dinamicamente com distribuição de massa
- Calcula energia liberada
- Usa a menor imagem periódica quando há wrapping toroidal

### Visualização
- Plot principal: mapa com placas e vetores
- Gráfico 1: Histórico de colisões
- Gráfico 2: Energia acumulada
- Suporte a animação automática
- Análise detalhada de placas

## Exemplo de Saída

```
============================================================
RESUMO DA SIMULAÇÃO
============================================================
Tempo simulado: 50.00 anos
Passos: 500
Placas: 8

Eventos de Colisão:
  • Total: 7
  • Convergentes: 3
  • Transformantes: 2
  • Divergentes: 2
  • Contatos ativos: 1

Velocidade média: 0.087340 km/ano
Energia liberada acumulada: 1.24e+06
============================================================
```

## Verificação

Execute a checagem rápida:

```bash
python test.py
```

Ela valida geração reprodutível, classificação convergente/divergente/transformante, estabilidade geométrica das placas e estatísticas da simulação integrada.

## Características do Simulador

### Realismo Físico
- ✓ Massa calculada com base em densidade, espessura e área do polígono
- ✓ Forças aplicadas proporcionalmente à massa
- ✓ Velocidades reduzidas por fricção realista
- ✓ Energia dissipada registrada durante colisões

### Comportamentos Emergentes
- Formação de cadeias montanhosas (zonas convergentes)
- Movimentos de placas podem ser bloqueados por outras
- Diferentes velocidades criam diversidade geológica
- Colisões recorrentes causam deformação progressiva

### Wrapping Toroidal
O mapa funciona como uma superfície toroidal:
- Placas que saem por um lado reentram pelo outro
- Evita bordas artificiais em uma aproximação 2D
- Sem "bordas" artificiais

## Melhorias Futuras Possíveis

- [ ] Adicionar subducção (placa mais densa mergulha)
- [ ] Vulcanismo associado a colisões
- [ ] Visualização 3D
- [ ] Simulação de terremotos
- [ ] Exportar dados para análise
- [ ] Modelos de resfriamento crustal
- [ ] Dinâmica de pluma mantélica

## Autor

Criado como exemplo de simulação científica em Python.

## Licença

Livre para uso educacional e pesquisa.

---

**Divirta-se explorando a dinâmica das placas tectônicas!** 🌋
