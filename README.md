# doc-scanner

![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-yellow)
![Skill de agente](https://img.shields.io/badge/formato-agent%20skill-6e56cf)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

**Skill de agente** que transforma fotos de documentos (folhas, cartões, recibos,
fichas) em páginas retas e recortadas — e junta tudo em um único PDF.

Funciona em qualquer agente que leia `SKILL.md` (OpenCode, Claude Code, Codex,
etc.). É só um arquivo de instruções e um script Python: nada de serviço externo,
nada sai da sua máquina.

## O que faz

- **Recorta o documento**: detecta a folha (ou cartão) pelo contraste com a
  mesa/fundo e descarta o que está fora — funciona com papel branco e com
  cartões coloridos. Quando o contorno sozinho não basta (espiral, fundo claro
  etc.), usa a maior moldura impressa como base e abre 6% de margem.
- **Corrige a perspectiva**: deixa o documento retangular e alinhado, mesmo
  fotografado torto.
- **Orienta a página**: usa o tesseract (OSD) para descobrir a rotação e deixar o
  texto na horizontal. Dá para forçar com `--rotate`.
- **Melhora a imagem**: normaliza a iluminação (remove sombra), dá contraste
  suave e leve nitidez. Modos: tons de cinza (padrão), colorido ou preto e branco.
- **Monta um PDF**: uma foto por página A4 (paisagem ou retrato conforme a
  imagem), na ordem informada, sem recomprimir. Os arquivos originais nunca são
  alterados.

## Dependências

- Python 3.10+
- `opencv-python-headless`, `numpy`, `img2pdf`
- Opcional: `tesseract` (com `por`/`osd`) para orientar a página automaticamente;
  `poppler` (`pdfinfo`/`pdftoppm`) para conferir o PDF

```bash
pip install --user opencv-python-headless numpy img2pdf
# Arch / CachyOS (opcional):
sudo pacman -S tesseract tesseract-data-por poppler
```

## Instalação

### OpenCode (skill de usuário)

```bash
git clone https://github.com/Wennington123/doc-scanner.git \
  ~/.config/opencode/skills/doc-scanner
```

Se a pasta já existir, clone em outro lugar e copie `SKILL.md` e `scripts/` para
dentro dela (ou crie um symlink).

### Outros agentes

Copie a pasta para o diretório de skills do agente (por exemplo
`~/.claude/skills/doc-scanner/` ou `.opencode/skills/doc-scanner/` no projeto) ou
coloque o conteúdo de `SKILL.md` no contexto do agente. O script é autocontido.

## Uso

### Pelo agente

Basta pedir em linguagem natural: *"use a skill doc-scanner para cortar essas
fotos e juntar em um PDF"*, *"endireita essa foto do documento"*, *"escaneia
esse recibo"*.

### Pela linha de comando

```bash
python3 ~/.config/opencode/skills/doc-scanner/scripts/docscan.py \
  foto1.jpg foto2.jpg \
  --output documento.pdf \
  --mode gray --page A4 --rotate auto
```

Sem `--output`, o PDF é salvo como `docscan.pdf` ao lado da primeira imagem.

| Opção | Descrição | Padrão |
|---|---|---|
| `--output`, `-o` | PDF de saída | `docscan.pdf` |
| `--mode` | `gray` (tons de cinza), `color` ou `bw` (alto contraste) | `gray` |
| `--rotate` | `auto`, `0`, `90`, `180` ou `270` (graus anti-horários) | `auto` |
| `--page` | `A4`, `original` ou `LARGxALT` em mm | `A4` |
| `--trim N` | recorte extra de N px em cada borda | `0` |
| `--points` | cantos manuais: `"x1,y1;x2,y2;x3,y3;x4,y4"` | detecção automática |
| `--no-enhance` | pula o realce; ainda converte para o `--mode` escolhido | — |
| `--debug-dir DIR` | salva as páginas intermediárias em PNG | — |

Para ver os candidatos de recorte avaliados: `DOCSCAN_DEBUG=1 python3 scripts/docscan.py ...`

## Como funciona

1. Gera candidatos a quadrilátero a partir de bordas (Canny) e de segmentação por
   brilho.
2. Escolhe o melhor: primeiro a **folha inteira** (contraste com o fundo, cantos
   próximos de 90° e sem incluir a mesa); se não houver, a **maior moldura**
   (ex.: borda impressa) com 6% de margem; por fim, um recorte seguro.
3. Corrige a perspectiva com `getPerspectiveTransform` + `warpPerspective`.
4. Orienta com o tesseract OSD e trata a luz/contraste.
5. Junta as páginas em PDF com `img2pdf`.

## Observações

- O PDF é composto por imagens — não tem camada de texto pesquisável (OCR).
- Confira o resultado antes de descartar os originais; se o recorte automático
  errar, use `--rotate` ou `--points`.
- Desenvolvido e testado no Linux com OpenCV 5.1, img2pdf 0.6.3 e tesseract 5.5.

## Licença

MIT — veja [LICENSE](LICENSE).
