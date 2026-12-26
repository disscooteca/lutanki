"""
OCR de PDFs escaneados (fase 4).

- pdf.py: análise das páginas (texto ou imagem), extração e renderização;
- cleanup.py: limpeza do texto (cabeçalhos, hifenização, parágrafos, CJK);
- tesseract.py: chamada ao programa tesseract;
- jobs.py: tarefas de OCR em segundo plano, gravadas em disco.
"""


class OcrError(Exception):
    "Erro de OCR com mensagem para o usuário (em português)."
