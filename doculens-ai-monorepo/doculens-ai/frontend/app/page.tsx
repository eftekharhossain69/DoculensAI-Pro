'use client';

import React, { useState, useEffect } from 'react';

export default function Home() {
  const API_URL = (process.env.NEXT_PUBLIC_API_URL || '').replace(/\/$/, '');

  // System & Status States
  const [status, setStatus] = useState<any>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState('');
  const [accessCode, setAccessCode] = useState('');
  const [activeTab, setActiveTab] = useState<'ocr' | 'ai'>('ocr');

  // OCR Tab States
  const [ocrFile, setOcrFile] = useState<File | null>(null);
  const [selectedLang, setSelectedLang] = useState('English');
  const [selectedEngine, setSelectedEngine] = useState('');
  const [selectedMode, setSelectedMode] = useState('');
  const [forceOcr, setForceOcr] = useState(false);
  const [ocrLoading, setOcrLoading] = useState(false);
  const [ocrError, setOcrError] = useState('');
  const [records, setRecords] = useState<any[]>([]);
  const [exportingFormat, setExportingFormat] = useState('');

  // AI Tab States
  const [aiFile, setAiFile] = useState<File | null>(null);
  const [aiFocus, setAiFocus] = useState('general');
  const [aiLang, setAiLang] = useState('English');
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState('');
  const [aiResult, setAiResult] = useState('');

  useEffect(() => {
    fetch(`${API_URL}/api/status`)
      .then((res) => {
        if (!res.ok) throw new Error('Could not connect to backend');
        return res.json();
      })
      .then((data) => {
        setStatus(data);
        if (data.engines?.length > 0) setSelectedEngine(data.engines[0].name);
        if (data.ai?.focus?.length > 0) setAiFocus(data.ai.focus[0].id);
        setStatusLoading(false);
      })
      .catch((err) => {
        setStatusError(err.message);
        setStatusLoading(false);
      });
  }, [API_URL]);

  // 1. Handle OCR Submission (/api/ocr)
  const handleRunOcr = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ocrFile) return;

    setOcrLoading(true);
    setOcrError('');
    setRecords([]);

    const isPdf = ocrFile.type === 'application/pdf' || ocrFile.name.toLowerCase().endsWith('.pdf');
    const settingsObj: any = {
      lang: selectedLang,
      force_ocr: forceOcr,
    };
    if (selectedEngine) settingsObj.engine = selectedEngine;
    if (selectedMode) settingsObj.mode = selectedMode;

    const formData = new FormData();
    formData.append('file', ocrFile);
    formData.append('kind', isPdf ? 'pdf' : 'image');
    formData.append('display_name', ocrFile.name);
    formData.append('settings', JSON.stringify(settingsObj));

    try {
      const res = await fetch(`${API_URL}/api/ocr`, {
        method: 'POST',
        headers: accessCode ? { 'X-Access-Code': accessCode } : {},
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'OCR processing failed');
      setRecords(data.records || []);
    } catch (err: any) {
      setOcrError(err.message);
    } finally {
      setOcrLoading(false);
    }
  };

  // Update edited text in records
  const handleRecordTextChange = (index: number, newText: string) => {
    const updated = [...records];
    updated[index] = { ...updated[index], text: newText };
    setRecords(updated);
  };

  // 2. Handle Export (/api/export)
  const handleExport = async (format: string) => {
    if (!records.length) return;
    setExportingFormat(format);
    setOcrError('');

    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (accessCode) headers['X-Access-Code'] = accessCode;

      const res = await fetch(`${API_URL}/api/export`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ format, records }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || `Export to ${format} failed`);
      }

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      const baseName = (records[0]?.file || 'doculens_export').replace(/\.[^/.]+$/, '');
      a.download = `${baseName}.${format.toLowerCase()}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setOcrError(err.message);
    } finally {
      setExportingFormat('');
    }
  };

  // 3. Handle AI Analysis (/api/ai/analyze)
  const handleRunAi = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!aiFile) return;

    setAiLoading(true);
    setAiError('');
    setAiResult('');

    const formData = new FormData();
    formData.append('file', aiFile);
    formData.append('focus', aiFocus);
    formData.append('language', aiLang);

    try {
      const res = await fetch(`${API_URL}/api/ai/analyze`, {
        method: 'POST',
        headers: accessCode ? { 'X-Access-Code': accessCode } : {},
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'AI analysis failed');
      setAiResult(data.result || '');
    } catch (err: any) {
      setAiError(err.message);
    } finally {
      setAiLoading(false);
    }
  };

  return (
    <main style={{ background: '#f8fafc', minHeight: '100vh', padding: '2rem 1rem', fontFamily: 'system-ui, -apple-system, sans-serif', color: '#0f172a' }}>
      <div style={{ maxWidth: '900px', margin: '0 auto' }}>
        {/* Header Card */}
        <div style={{ background: 'white', borderRadius: '1rem', padding: '2rem', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.08)', marginBottom: '1.5rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
            <div>
              <h1 style={{ margin: '0 0 0.25rem', fontSize: '2rem', fontWeight: 800 }}>🔍 DocuLens AI</h1>
              <p style={{ color: '#64748b', margin: 0 }}>Document OCR & Intelligent Vision Workspace</p>
            </div>

            {/* Connection Badge */}
            <div>
              {statusLoading && <span style={{ padding: '0.4rem 0.8rem', background: '#f1f5f9', borderRadius: '999px', fontSize: '0.875rem' }}>Connecting...</span>}
              {statusError && <span style={{ padding: '0.4rem 0.8rem', background: '#fef2f2', color: '#b91c1c', borderRadius: '999px', fontSize: '0.875rem', fontWeight: 600 }}>⚠️ Offline</span>}
              {status && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', padding: '0.4rem 0.9rem', background: '#ecfdf5', color: '#047857', borderRadius: '999px', fontSize: '0.875rem', fontWeight: 600 }}>
                  <span style={{ height: '8px', width: '8px', backgroundColor: '#10b981', borderRadius: '50%' }}></span>
                  Backend Active (v{status.version})
                </span>
              )}
            </div>
          </div>

          {statusError && (
            <div style={{ marginTop: '1rem', padding: '0.875rem', background: '#fef2f2', color: '#991b1b', borderRadius: '0.5rem', fontSize: '0.9rem' }}>
              <strong>Connection Error:</strong> {statusError}
            </div>
          )}

          {/* Optional Access Code Input if backend is locked */}
          {status?.locked && (
            <div style={{ marginTop: '1.25rem', padding: '1rem', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
              <span style={{ fontWeight: 600, color: '#92400e', fontSize: '0.9rem' }}>🔒 Access Code Required:</span>
              <input
                type="password"
                placeholder="Enter access code..."
                value={accessCode}
                onChange={(e) => setAccessCode(e.target.value)}
                style={{ padding: '0.45rem 0.75rem', borderRadius: '0.375rem', border: '1px solid #cbd5e1', flex: 1, minWidth: '200px' }}
              />
            </div>
          )}

          {/* Mode Switch Tabs */}
          <div style={{ display: 'flex', gap: '0.5rem', marginTop: '1.5rem', borderTop: '1px solid #e2e8f0', paddingTop: '1.25rem' }}>
            <button
              onClick={() => setActiveTab('ocr')}
              style={{
                padding: '0.65rem 1.25rem',
                borderRadius: '0.5rem',
                border: 'none',
                fontWeight: 600,
                cursor: 'pointer',
                background: activeTab === 'ocr' ? '#2563eb' : '#f1f5f9',
                color: activeTab === 'ocr' ? 'white' : '#475569',
              }}
            >
              📄 OCR Text Extraction & Export
            </button>
            <button
              onClick={() => setActiveTab('ai')}
              style={{
                padding: '0.65rem 1.25rem',
                borderRadius: '0.5rem',
                border: 'none',
                fontWeight: 600,
                cursor: 'pointer',
                background: activeTab === 'ai' ? '#7c3aed' : '#f1f5f9',
                color: activeTab === 'ai' ? 'white' : '#475569',
              }}
            >
              ✨ Gemini AI Image Analysis
            </button>
          </div>
        </div>

        {/* TAB 1: OCR & EXPORT */}
        {activeTab === 'ocr' && (
          <div style={{ background: 'white', borderRadius: '1rem', padding: '2rem', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.08)' }}>
            <h2 style={{ marginTop: 0, fontSize: '1.25rem' }}>Extract Text from Image or PDF</h2>
            <form onSubmit={handleRunOcr} style={{ display: 'grid', gap: '1.25rem' }}>
              <div>
                <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>
                  Select File (Image or PDF {status?.limits?.max_file_mb ? `— Max ${status.limits.max_file_mb}MB` : ''})
                </label>
                <input
                  type="file"
                  accept="image/*,.pdf"
                  onChange={(e) => setOcrFile(e.target.files?.[0] || null)}
                  required
                  style={{ width: '100%', padding: '0.6rem', border: '1px dashed #94a3b8', borderRadius: '0.5rem', background: '#f8fafc' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
                <div>
                  <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>Language</label>
                  <select
                    value={selectedLang}
                    onChange={(e) => setSelectedLang(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '0.5rem', border: '1px solid #cbd5e1' }}
                  >
                    {status?.languages?.length ? (
                      status.languages.map((l: any) => (
                        <option key={l.name} value={l.name}>{l.name}</option>
                      ))
                    ) : (
                      <>
                        <option value="English">English</option>
                        <option value="Bengali">Bengali</option>
                        <option value="Hindi">Hindi</option>
                        <option value="Arabic">Arabic</option>
                      </>
                    )}
                  </select>
                </div>

                {status?.engines?.length > 0 && (
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>OCR Engine</label>
                    <select
                      value={selectedEngine}
                      onChange={(e) => setSelectedEngine(e.target.value)}
                      style={{ width: '100%', padding: '0.6rem', borderRadius: '0.5rem', border: '1px solid #cbd5e1' }}
                    >
                      {status.engines.map((eng: any) => (
                        <option key={eng.name} value={eng.name}>{eng.name}</option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.9rem', cursor: 'pointer' }}>
                <input type="checkbox" checked={forceOcr} onChange={(e) => setForceOcr(e.target.checked)} />
                Force OCR on digital PDFs (useful for scanned pages)
              </label>

              <button
                type="submit"
                disabled={ocrLoading || !ocrFile}
                style={{
                  padding: '0.8rem 1.5rem',
                  background: ocrLoading || !ocrFile ? '#94a3b8' : '#2563eb',
                  color: 'white',
                  border: 'none',
                  borderRadius: '0.5rem',
                  fontWeight: 700,
                  fontSize: '1rem',
                  cursor: ocrLoading || !ocrFile ? 'not-allowed' : 'pointer',
                }}
              >
                {ocrLoading ? '⏳ Extracting Text (Please wait)...' : '🚀 Extract Text'}
              </button>
            </form>

            {ocrError && (
              <div style={{ marginTop: '1.25rem', padding: '1rem', background: '#fef2f2', color: '#991b1b', borderRadius: '0.5rem' }}>
                <strong>⚠️ Error:</strong> {ocrError}
              </div>
            )}

            {/* OCR Results & Export Bar */}
            {records.length > 0 && (
              <div style={{ marginTop: '2rem', borderTop: '1px solid #e2e8f0', paddingTop: '1.5rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
                  <h3 style={{ margin: 0 }}>Extracted Results ({records.length} {records.length === 1 ? 'Page' : 'Pages'})</h3>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                    {['TXT', 'DOCX', 'PDF', 'XLSX'].map((fmt) => (
                      <button
                        key={fmt}
                        onClick={() => handleExport(fmt)}
                        disabled={!!exportingFormat}
                        style={{
                          padding: '0.45rem 0.9rem',
                          background: '#0f172a',
                          color: 'white',
                          border: 'none',
                          borderRadius: '0.375rem',
                          fontSize: '0.85rem',
                          fontWeight: 600,
                          cursor: 'pointer',
                        }}
                      >
                        {exportingFormat === fmt ? '...' : `⬇ ${fmt}`}
                      </button>
                    ))}
                  </div>
                </div>

                <div style={{ display: 'grid', gap: '1.25rem' }}>
                  {records.map((rec, idx) => (
                    <div key={idx} style={{ border: '1px solid #cbd5e1', borderRadius: '0.75rem', padding: '1rem', background: '#f8fafc' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.85rem', color: '#475569', marginBottom: '0.5rem' }}>
                        <span><strong>File:</strong> {rec.file} {rec.page ? `(Page ${rec.page})` : ''}</span>
                        <span><strong>Status:</strong> {rec.status}</span>
                      </div>
                      <textarea
                        rows={8}
                        value={rec.text || ''}
                        onChange={(e) => handleRecordTextChange(idx, e.target.value)}
                        style={{ width: '100%', padding: '0.75rem', borderRadius: '0.5rem', border: '1px solid #cbd5e1', fontFamily: 'inherit', fontSize: '0.95rem', lineHeight: 1.5, boxSizing: 'border-box' }}
                      />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: GEMINI AI ANALYSIS */}
        {activeTab === 'ai' && (
          <div style={{ background: 'white', borderRadius: '1rem', padding: '2rem', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.08)' }}>
            <h2 style={{ marginTop: 0, fontSize: '1.25rem' }}>Analyze Image with Gemini AI</h2>
            {status && !status.ai?.enabled && (
              <div style={{ marginBottom: '1rem', padding: '0.875rem', background: '#fffbeb', color: '#92400e', borderRadius: '0.5rem', fontSize: '0.9rem' }}>
                ⚠️ Gemini AI is currently disabled on the backend. Make sure <code>GOOGLE_API_KEY</code> is set in Render.
              </div>
            )}

            <form onSubmit={handleRunAi} style={{ display: 'grid', gap: '1.25rem' }}>
              <div>
                <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>Upload Image</label>
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => setAiFile(e.target.files?.[0] || null)}
                  required
                  style={{ width: '100%', padding: '0.6rem', border: '1px dashed #94a3b8', borderRadius: '0.5rem', background: '#f8fafc' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
                <div>
                  <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>Analysis Focus</label>
                  <select
                    value={aiFocus}
                    onChange={(e) => setAiFocus(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '0.5rem', border: '1px solid #cbd5e1' }}
                  >
                    {status?.ai?.focus?.length ? (
                      status.ai.focus.map((f: any) => (
                        <option key={f.id} value={f.id}>{f.label}</option>
                      ))
                    ) : (
                      <option value="general">General Analysis</option>
                    )}
                  </select>
                </div>

                <div>
                  <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.4rem', fontSize: '0.9rem' }}>Output Language</label>
                  <select
                    value={aiLang}
                    onChange={(e) => setAiLang(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '0.5rem', border: '1px solid #cbd5e1' }}
                  >
                    {status?.ai?.languages?.length ? (
                      status.ai.languages.map((l: string) => (
                        <option key={l} value={l}>{l}</option>
                      ))
                    ) : (
                      <>
                        <option value="English">English</option>
                        <option value="Bengali">Bengali</option>
                      </>
                    )}
                  </select>
                </div>
              </div>

              <button
                type="submit"
                disabled={aiLoading || !aiFile}
                style={{
                  padding: '0.8rem 1.5rem',
                  background: aiLoading || !aiFile ? '#94a3b8' : '#7c3aed',
                  color: 'white',
                  border: 'none',
                  borderRadius: '0.5rem',
                  fontWeight: 700,
                  fontSize: '1rem',
                  cursor: aiLoading || !aiFile ? 'not-allowed' : 'pointer',
                }}
              >
                {aiLoading ? '✨ Analyzing with Gemini...' : '✨ Analyze Image'}
              </button>
            </form>

            {aiError && (
              <div style={{ marginTop: '1.25rem', padding: '1rem', background: '#fef2f2', color: '#991b1b', borderRadius: '0.5rem' }}>
                <strong>⚠️ Error:</strong> {aiError}
              </div>
            )}

            {aiResult && (
              <div style={{ marginTop: '2rem', borderTop: '1px solid #e2e8f0', paddingTop: '1.5rem' }}>
                <h3 style={{ marginTop: 0 }}>AI Analysis Result</h3>
                <div style={{ whiteSpace: 'pre-wrap', background: '#f8fafc', padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid #cbd5e1', lineHeight: 1.6 }}>
                  {aiResult}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </main>
  );
}
