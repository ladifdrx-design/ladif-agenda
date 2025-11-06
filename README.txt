LADIF Agenda (MVP) – início: 02/03/2026, módulo: Filme Fino
Como rodar local (Windows):
1) Instale Python 3.11+.
2) Extraia o zip em C:\LADIF_Agenda
3) No Prompt de Comando:
   cd C:\LADIF_Agenda
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   python app.py
4) Acesse http://127.0.0.1:5000 e /admin para gerar códigos.
Envio de e-mail opcional: set AG_SMTP_USER/AG_SMTP_PASS/AG_SMTP_HOST/AG_SMTP_PORT antes de rodar.
Implantação grátis: Render.com (Build: pip install -r requirements.txt; Start: python app.py).
