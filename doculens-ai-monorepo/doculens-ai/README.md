# DocuLens AI (monorepo)

OCR and AI image recognition: Tesseract / EasyOCR, PDF handling, Gemini analysis, and TXT / DOCX / XLSX / PDF export.

```
doculens-ai/
├── frontend/      Next.js app (deployed on Vercel, Root Directory = frontend)
├── backend/       FastAPI + Tesseract (deployed on a container host such as Render or Railway)
│   ├── main.py  ocr_engine.py  pdf_processor.py  ai_regeneration.py
│   ├── requirements.txt  Dockerfile  .env.example
├── notebooks/     Doculens_AI_Pro.ipynb (original Colab notebook, outputs cleared)
├── supabase/migrations/   SQL migrations (empty so far)
├── .gitignore
└── README.md
```

## Run the backend locally
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# needs the Tesseract program installed (Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd)
cp .env.example .env     # fill in values, then export them in your shell
uvicorn main:app --reload --port 8000     # API docs at http://localhost:8000/docs
```

## Run the frontend locally
```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

## Deploy
- **Vercel:** import this repository, set Root Directory to `frontend`, add the variables from `frontend/.env.example`.
- **Backend:** deploy `backend/` with its Dockerfile on Render or Railway and set the variables from `backend/.env.example`.

## Status
The backend is split out of the notebook and tested locally (OCR, PDF, exports). The Dockerfile has not been built yet, the Gemini
call needs an API key to test, and Supabase login and the full Next.js app are not in this folder yet.
Never commit API keys: they live only in environment variables.
