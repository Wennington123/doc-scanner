---
name: doc-scanner
description: Transforma fotos de documentos (folhas, cartões, recibos, fichas) em páginas retas e recortadas, removendo mesa/fundo, corrigindo perspectiva e iluminação, e opcionalmente converte em tons de cinza ou preto e branco e junta várias fotos em um único PDF. Use quando o usuário pedir para escanear, cortar bordas/fundo, endireitar/desentortar, "deixar reto", melhorar a foto de um documento ou unir fotos em PDF.
---

# doc-scanner — recortar, endireitar e juntar documentos em PDF

Script pronto: `scripts/docscan.py` (ao lado desta skill). Não reescreva o script a cada uso. Nos exemplos abaixo a skill está em `~/.config/opencode/skills/doc-scanner`; ajuste o caminho se estiver em outro lugar.

## Dependências

```bash
python3 -c "import cv2, numpy, img2pdf; print('ok')"
```

Se faltar algo: `pip install --user opencv-python-headless numpy img2pdf`.
O `tesseract` (com `por`/`osd`) é opcional e só serve para orientar automaticamente a página.

## Como usar

```bash
python3 ~/.config/opencode/skills/doc-scanner/scripts/docscan.py \
  foto1.jpg foto2.jpg \
  --output documento.pdf \
  --mode gray --page A4 --rotate auto
```

- Saída padrão: um PDF com **uma foto por página**, na ordem informada. Sem `--output`, grava `docscan.pdf` ao lado da primeira imagem. Os arquivos originais nunca são alterados.
- `--mode`: `gray` (padrão, tons de cinza com contraste suave), `color` (mantém cores) ou `bw` (alto contraste, estilo xerox).
- `--rotate`: `auto` (detecta com tesseract), ou force `0`, `90`, `180`, `270` (graus no sentido anti-horário) quando o resultado sair de cabeça para baixo.
- `--page`: `A4` (padrão; paisagem/retrato acompanha a imagem via `--auto-orient`), `original` (página do tamanho da imagem) ou `LxL` em mm (ex.: `210x297`).
- `--no-enhance`: pula o realce de iluminação/contraste/nitidez, mas ainda converte para o `--mode` escolhido (útil para cartões coloridos ou fotos já boas).
- `--trim N`: recorte extra de `N` px em cada borda depois da correção (ex.: para eliminar sobra do espiral).
- `--points "x1,y1;x2,y2;x3,y3;x4,y4"`: cantos manuais do documento na imagem original (topo-esquerda, topo-direita, baixo-direita, baixo-esquerda). Use como último recurso se a detecção automática falhar.
- `--debug-dir DIR`: salva as páginas intermediárias em PNG para inspeção.

## Fluxo de trabalho

1. Rode o script nas imagens indicadas.
2. **Sempre confira o resultado**: `pdfinfo saida.pdf` (nº de páginas) e renderize as páginas para olhar:
   ```bash
   pdftoppm -png -r 100 saida.pdf /tmp/opencode/preview
   ```
   Verifique se o texto está na horizontal, se o documento inteiro ficou dentro da página e se não sobrou mesa/fundo/espiral.
3. Se a página ficou girada, repita com `--rotate 90` (ou `180`/`270`). Se cortou conteúdo ou sobrou fundo, use `--trim`, `--points` ou desligue o modo automático de orientação.
4. Informe ao usuário o caminho do PDF, o número de páginas e as opções usadas. Não apague nem sobrescreva os originais.

## O que o script faz

- Gera candidatos a quadrilátero a partir de bordas (Canny) e de segmentação por brilho e escolhe o melhor: primeiro tenta a **folha inteira** (contraste com o fundo, cantos ~retos e sem incluir mesa); se não houver folha confiável, usa a **maior moldura/conteúdo** (ex.: borda impressa da tabela) e expande 6% para não cortar conteúdo; por último, faz um recorte seguro com aviso.
- Corrige a perspectiva com `getPerspectiveTransform` + `warpPerspective`.
- Orienta a página via tesseract OSD (`--rotate auto`; se a confiança for baixa, mantém a orientação) e normaliza a iluminação (remove sombras), aplica contraste suave e leve nitidez.
- Monta o PDF com `img2pdf` sem recomprimir, usando páginas A4 com orientação automática.
- Para depurar a escolha de cantos: `DOCSCAN_DEBUG=1 python3 ...` mostra todos os candidatos avaliados.
