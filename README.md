# Simulador Planetario de Placas Tectonicas (C++)

Aplicacao nativa em C++20 e Qt 6. Gera uma textura planetaria e apresenta, na mesma janela, o mapa e uma visualizacao esferica 3D. O modelo inclui placas em movimento, fronteiras convergentes/transformantes/divergentes, continentes procedurais, dorsais, fossas, hotspots, gelo e exportacao de mapas PNG.

## Requisitos

- CMake 3.21 ou mais recente
- Compilador C++20
- Qt 6.2 ou mais recente, com Core, Gui e Widgets

## Compilar no Windows

Abra um terminal configurado para o compilador escolhido e execute na raiz do projeto:

```powershell
cmake -S . -B build -DCMAKE_PREFIX_PATH="C:/Qt/6.x.x/msvc2022_64"
cmake --build build --config Release
.\build\Release\tectonic_planet.exe
```

Substitua o caminho de `CMAKE_PREFIX_PATH` pelo diretorio da instalacao Qt. Com MinGW, use o kit Qt MinGW correspondente ao compilador. No Windows, o CMake executa `windeployqt` depois da compilacao para copiar as DLLs e plugins necessarios para a pasta do executavel.

Ao usar Ninja, o executavel fica em `build/tectonic_planet.exe`. Com Visual Studio, ele fica em `build/Release/tectonic_planet.exe`. Execute o arquivo dentro dessa pasta para que o Qt encontre os plugins implantados ao lado dele.

## Controles

- Pausar, gerar novo planeta ou reiniciar a mesma semente
- Ajustar passos por frame, quantidade de placas, nivel do mar e resolucao
- Alternar mapa natural, elevacao ou placas; mostrar fronteiras, vetores e cores das placas
- Alterar direcoes tectonicas
- Salvar mapa natural, elevacao em tons de cinza e mapa de placas como PNG

O mapa e o globo sao renderizados com Qt Widgets/QPainter. Vulkan e o backend Qt Quick do programa Python nao foram portados nesta versao.

## Codigo Python original

Os arquivos da versao anterior foram preservados em `python_original/`.
