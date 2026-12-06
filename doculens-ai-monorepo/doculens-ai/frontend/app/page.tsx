'use client';

import React, { useState, useEffect } from 'react';

export default function Home() {
  const [activeTab, setActiveTab] = useState<'image-to-text' | 'pdf-ocr' | 'batch-ocr' | 'ai-image'>('image-to-text');
  const [status, setStatus] = useState<any>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [files, setFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<string[]>([]);
  const [processing, setProcessing] = useState(false);
  const [progress, setProgress] = useState({ done: 0, total: 0, msg: '' });
  const [results, setResults] = useState<any[]>([]);
  const [aiResults, setAiResults] = useState<any[]>([]);
  const [selectedRecordIndex, setSelectedRecordIndex] = useState<number>(0);
  const [error, setError] = useState('');
  
  // AI options
  const [aiFocus, setAiFocus] = useState('general');
  const [aiLang, setAiLang] = useState('English');
  const [aiConsent, setAiConsent] = useState(false);

  // Advanced OCR settings
  const [engine, setEngine] = useState('Automatic (best available)');
  const [lang, setLang] = useState('English');
  const [mode, setMode] = useState('Simple OCR');
  const [forceOcr, setForceOcr] = useState(false);

  const API_URL = process.env.NEXT_PUBLIC_API_URL || '';

  useEffect(() => {
    fetch(`${API_URL}/api/status`)
      .then(res => res.json())
      .then(data => {
        setStatus(data);
        setLoadingStatus(false);
      })
      .catch(() => {
        setLoadingStatus(false);
      });
  }, [API_URL]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      const selectedFiles = Array.from(e.target.files);
      setFiles(prev => [...prev, ...selectedFiles]);
      
      // Generate image previews
      const newPreviews = selectedFiles.map(file => 
        file.type.startsWith('image/') ? URL.createObjectURL(file) : ''
      );
      setPreviews(prev => [...prev, ...newPreviews]);
    }
  };

  const removeFile = (index: number) => {
    setFiles(prev => prev.filter((_, i) => i !== index));
    if (previews[index]) URL.revokeObjectURL(previews[index]);
    setPreviews(prev => prev.filter((_, i) => i !== index));
  };

  const clearAll = () => {
    previews.forEach(url => url && URL.revokeObjectURL(url));
    setFiles([]);
    setPreviews([]);
    setResults([]);
    setAiResults([]);
    setError('');
    setProcessing(false);
  };

  const runProcess = async () => {
    if (files.length === 0) return;
    setProcessing(true);
    setError('');
    setProgress({ done: 0, total: files.length, msg: 'Starting process...' });

    if (activeTab === 'ai-image') {
      const analyzed: any[] = [];
      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        setProgress({ done: i, total: files.length, msg: `Analyzing ${file.name} with AI...` });
        const formData = new FormData();
        formData.append('file', file);
        formData.append('display_name', file.name);
        formData.append('focus', aiFocus);
        formData.append('language', aiLang);

        try {
          const res = await fetch(`${API_URL}/api/ai/analyze`, {
            method: 'POST',
            body: formData,
          });
          if (!res.ok) throw new Error(await res.text());
          const data = await res.json();
          analyzed.push({ name: file.name, preview: previews[i], ai: data.result });
        } catch (err: any) {
          let realMsg = err.message || 'AI extraction failed';
          try { realMsg = JSON.parse(realMsg).error || realMsg; } catch {}
          analyzed.push({ name: file.name, preview: previews[i], err: realMsg });
        }
      }
      setAiResults(analyzed);
      setProcessing(false);
      return;
    }

    const recordsList: any[] = [];
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      setProgress({ done: i, total: files.length, msg: `Processing ${file.name}...` });

      const payload = {
        engine,
        lang,
        mode,
        force_ocr: forceOcr,
        opts: {
          use_original: false,
          resize: true,
          auto_rotate: true,
          grayscale: false,
          denoise: false,
          sharpen: false,
          contrast: 1.0,
          threshold: 'None'
        }
      };

      const formData = new FormData();
      formData.append('file', file);
      formData.append('kind', activeTab === 'pdf-ocr' ? 'pdf' : 'image');
      formData.append('display_name', file.name);
      formData.append('settings', JSON.stringify(payload));

      try {
        const res = await fetch(`${API_URL}/api/ocr`, {
          method: 'POST',
          body: formData,
        });
        if (!res.ok) throw new Error('OCR process failed.');
        const data = await res.json();
        if (data.records) {
          recordsList.push(...data.records);
        }
      } catch (err) {
        recordsList.push({
          file: file.name,
          page: 1,
          kind: activeTab === 'pdf-ocr' ? 'pdf' : 'image',
          text: '',
          status: 'Failed',
          message: 'Server OCR failure'
        });
      }
    }

    setResults(recordsList);
    setSelectedRecordIndex(0);
    setProcessing(false);
  };

  const handleDownload = async (format: string) => {
    const activeRecords = activeTab === 'ai-image'
      ? aiResults.map(f => f.ai ? {
          file: f.name, page: 1, kind: 'image', text: f.ai.report, status: 'Success', message: '', engine: 'Gemini', method: 'AI analysis'
        } : { file: f.name, page: 1, kind: 'image', text: '', status: 'Failed', message: f.err || '' })
      : results;

    if (activeRecords.length === 0) return;

    try {
      const response = await fetch(`${API_URL}/api/export`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          records: activeRecords,
          format: format
        })
      });

      if (!response.ok) throw new Error('Download request failed');
      const blob = await response.blob();
      const downloadUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = downloadUrl;
      a.download = `extracted_document.${format.toLowerCase()}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err: any) {
      alert(err.message);
    }
  };

  return (
    <div style={{ background: '#f5f8ff', minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* Top Banner */}
      <header style={{ background: '#14213d', color: '#fff', padding: '1.25rem 2rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          <span style={{ fontSize: '2rem' }}>🔍</span>
          <h1 style={{ margin: 0, fontSize: '1.5rem', fontWeight: 800, letterSpacing: '-0.03em' }}>DocuLens Portal</h1>
        </div>
        <div style={{ display: 'flex', gap: '1rem' }}>
          <button onClick={() => { setActiveTab('image-to-text'); clearAll(); }} style={{ background: 'none', border: 0, color: activeTab === 'image-to-text' ? '#3b82f6' : '#fff', fontWeight: 600, cursor: 'pointer' }}>Image to Text</button>
          <button onClick={() => { setActiveTab('pdf-ocr'); clearAll(); }} style={{ background: 'none', border: 0, color: activeTab === 'pdf-ocr' ? '#3b82f6' : '#fff', fontWeight: 600, cursor: 'pointer' }}>PDF OCR</button>
          <button onClick={() => { setActiveTab('batch-ocr'); clearAll(); }} style={{ background: 'none', border: 0, color: activeTab === 'batch-ocr' ? '#3b82f6' : '#fff', fontWeight: 600, cursor: 'pointer' }}>Batch OCR</button>
          <button onClick={() => { setActiveTab('ai-image'); clearAll(); }} style={{ background: 'none', border: 0, color: activeTab === 'ai-image' ? '#a78bfa' : '#fff', fontWeight: 600, cursor: 'pointer' }}>✨ AI Image Recognition</button>
        </div>
      </header>

      {/* Main Workspace */}
      <main style={{ flex: 1, padding: '2.5rem', maxWidth: '1200px', margin: '0 auto', width: '100%' }}>
        {/* Header Hero Section */}
        <div style={{ textAlign: 'center', marginBottom: '2.5rem' }}>
          <h2 style={{ fontSize: '2.25rem', fontWeight: 800, margin: '0 0 0.5rem' }}>
            {activeTab === 'image-to-text' && '🖼️ Standard Image to Text'}
            {activeTab === 'pdf-ocr' && '📄 High Performance PDF OCR'}
            {activeTab === 'batch-ocr' && '🗂️ Efficient Batch File OCR'}
            {activeTab === 'ai-image' && '✨ Google Gemini Image Recognition'}
          </h2>
          <p style={{ color: '#4b5563', fontSize: '1.1rem', margin: 0 }}>
            {activeTab === 'image-to-text' && 'Convert photo, screenshot or scan into clean, editable text.'}
            {activeTab === 'pdf-ocr' && 'Parse searchable native layers or auto-render scanned PDF pages.'}
            {activeTab === 'batch-ocr' && 'Drop entire directories of files and batch-process them safely.'}
            {activeTab === 'ai-image' && 'Discover details, count objects, extract visual values and auto-transcribe.'}
          </p>
        </div>

        {/* Files Dropzone Grid */}
        {files.length === 0 && !processing && results.length === 0 && aiResults.length === 0 && (
          <div style={{ display: 'grid', placeItems: 'center', minHeight: '300px', background: '#fff', border: '3px dashed #cbd5e1', borderRadius: '1.5rem', padding: '3rem', cursor: 'pointer' }} onClick={pick}>
            <button style={{ background: '#3b82f6', border: 0, color: '#fff', padding: '1rem 2.5rem', borderRadius: '0.75rem', fontWeight: 800, fontSize: '1.1rem', cursor: 'pointer', boxShadow: '0 4px 6px -1px rgba(59, 130, 246, 0.4)' }}>
              Upload Document File(s)
            </button>
            <p style={{ margin: '1rem 0 0', color: '#64748b', fontWeight: 600 }}>
              Accepts {activeTab === 'pdf-ocr' ? 'PDF only' : 'JPG, PNG, WEBP, BMP, GIF'}
            </p>
          </div>
        )}

        {/* Input Selector Trigger */}
        <input id="file-picker" type="file" multiple={activeTab !== 'image-to-text'} accept={activeTab === 'pdf-ocr' ? '.pdf' : 'image/*'} onChange={handleFileChange} style={{ display: 'none' }} />

        {/* Processing State spinner */}
        {processing && (
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', background: '#fff', padding: '4rem', borderRadius: '1.5rem', boxShadow: '0 10px 15px -3px rgba(0, 0, 0, 0.1)' }}>
            <div style={{ width: '50px', height: '50px', border: '5px solid #dbe7ff', borderTopColor: '#3b82f6', borderRadius: '50%', animation: 'spin 1s linear infinite' }} />
            <h3 style={{ margin: '1.5rem 0 0.5rem' }}>Processing Pipeline Active</h3>
            <p style={{ color: '#4b5563', margin: 0 }}>{progress.msg}</p>
            <div style={{ width: '100%', maxWidth: '400px', height: '8px', background: '#e2e8f0', borderRadius: '99px', marginTop: '1rem', overflow: 'hidden' }}>
              <div style={{ height: '100%', background: '#3b82f6', width: `${(progress.done / progress.total) * 100}%` }} />
            </div>
          </div>
        )}

        {/* Preview State Grid */}
        {files.length > 0 && !processing && results.length === 0 && aiResults.length === 0 && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 320px', gap: '2rem' }}>
            {/* Uploaded Files grid list */}
            <div style={{ background: 'white', borderRadius: '1rem', padding: '1.5rem', border: '1px solid #e2e8f0' }}>
              <h3 style={{ marginTop: '0', marginBottom: '1rem' }}>Uploaded Files ({files.length})</h3>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '1rem' }}>
                {files.map((file, idx) => (
                  <div key={idx} style={{ border: '1px solid #e2e8f0', borderRadius: '0.75rem', padding: '0.75rem', position: 'relative', textAlign: 'center' }}>
                    <button onClick={() => removeFile(idx)} style={{ position: 'absolute', top: '4px', right: '4px', background: '#ef4444', color: 'white', border: 0, borderRadius: '50%', width: '22px', height: '22px', cursor: 'pointer', fontWeight: 'bold' }}>×</button>
                    <div style={{ height: '100px', display: 'grid', placeItems: 'center', background: '#f1f5f9', borderRadius: '0.5rem', overflow: 'hidden' }}>
                      {previews[idx] ? <img src={previews[idx]} style={{ width: '100%', height: '100%', objectFit: 'contain' }} /> : '📄'}
                    </div>
                    <div style={{ fontSize: '0.8rem', fontWeight: 700, whiteSpace: 'nowrap', textOverflow: 'ellipsis', overflow: 'hidden', marginTop: '0.5rem' }}>{file.name}</div>
                  </div>
                ))}
              </div>
              <div style={{ marginTop: '1.5rem', display: 'flex', gap: '0.5rem' }}>
                <button onClick={pick} style={{ background: '#f1f5f9', border: '1px solid #cbd5e1', padding: '0.75rem 1.5rem', borderRadius: '0.5rem', cursor: 'pointer', fontWeight: 600 }}>+ Add More</button>
                <button onClick={clearAll} style={{ background: '#fef2f2', border: '1px solid #fee2e2', color: '#b91c1c', padding: '0.75rem 1.5rem', borderRadius: '0.5rem', cursor: 'pointer', fontWeight: 600 }}>Clear All</button>
              </div>
            </div>

            {/* Settings Sidebar Console */}
            <div style={{ background: 'white', borderRadius: '1rem', padding: '1.5rem', border: '1px solid #e2e8f0', display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
              {activeTab === 'ai-image' ? (
                <>
                  <h3 style={{ margin: 0 }}>AI Configurations</h3>
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.5rem' }}>Focus Objective</label>
                    <select value={aiFocus} onChange={e => setAiFocus(e.target.value)} style={{ width: '100%', padding: '0.5rem' }}>
                      <option value="general">General description</option>
                      <option value="product">Product & apparel details</option>
                      <option value="text">Read text in image</option>
                    </select>
                  </div>
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.5rem' }}>Output Language</label>
                    <select value={aiLang} onChange={e => setAiLang(e.target.value)} style={{ width: '100%', padding: '0.5rem' }}>
                      <option value="English">English</option>
                      <option value="Bengali">Bengali</option>
                      <option value="Hindi">Hindi</option>
                      <option value="Arabic">Arabic</option>
                      <option value="French">French</option>
                      <option value="Spanish">Spanish</option>
                    </select>
                  </div>
                  <div>
                    <label style={{ display: 'flex', gap: '0.5rem', alignItems: 'flex-start', cursor: 'pointer' }}>
                      <input type="checkbox" checked={aiConsent} onChange={e => setAiConsent(e.target.checked)} style={{ marginTop: '3px' }} />
                      <span style={{ fontSize: '0.85rem', color: '#4b5563' }}>I understand that my images will be sent to Google's Gemini AI service.</span>
                    </label>
                  </div>
                  <button disabled={!aiConsent} onClick={runProcess} style={{ width: '100%', padding: '1rem', background: aiConsent ? '#7c3aed' : '#cbd5e1', color: 'white', border: 0, borderRadius: '0.5rem', fontWeight: 'bold', cursor: aiConsent ? 'pointer' : 'not-allowed' }}>
                    Analyze with AI
                  </button>
                </>
              ) : (
                <>
                  <h3 style={{ margin: 0 }}>Engine Parameters</h3>
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.5rem' }}>OCR Engine</label>
                    <select value={engine} onChange={e => setEngine(e.target.value)} style={{ width: '100%', padding: '0.5rem' }}>
                      <option value="Automatic (best available)">Automatic (Best available)</option>
                      <option value="Tesseract">Tesseract Only</option>
                      <option value="EasyOCR">EasyOCR Only</option>
                    </select>
                  </div>
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.5rem' }}>Language Pack</label>
                    <select value={lang} onChange={e => setLang(e.target.value)} style={{ width: '100%', padding: '0.5rem' }}>
                      <option value="English">English</option>
                      <option value="Bengali">Bengali</option>
                      <option value="Hindi">Hindi</option>
                      <option value="Arabic">Arabic</option>
                      <option value="French">French</option>
                      <option value="Spanish">Spanish</option>
                    </select>
                  </div>
                  <div>
                    <label style={{ display: 'block', fontWeight: 600, marginBottom: '0.5rem' }}>Output Alignment Mode</label>
                    <select value={mode} onChange={e => setMode(e.target.value)} style={{ width: '100%', padding: '0.5rem' }}>
                      <option value="Simple OCR">Simple Plain Text</option>
                      <option value="Formatted OCR">Formatted Paragraphs</option>
                    </select>
                  </div>
                  {activeTab === 'pdf-ocr' && (
                    <div>
                      <label style={{ display: 'flex', gap: '0.5rem', cursor: 'pointer' }}>
                        <input type="checkbox" checked={forceOcr} onChange={e => setForceOcr(e.target.checked)} />
                        <span style={{ fontSize: '0.9rem' }}>Force OCR on every page</span>
                      </label>
                    </div>
                  )}
                  <button onClick={runProcess} style={{ width: '100%', padding: '1rem', background: '#3b82f6', color: 'white', border: 0, borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>
                    Process & Extract
                  </button>
                </>
              )}
            </div>
          </div>
        )}

        {/* OCR Success/Result View console */}
        {results.length > 0 && !processing && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '2rem' }}>
            <div style={{ background: '#fff', borderRadius: '1.5rem', padding: '2rem', textAlign: 'center', boxShadow: '0 4px 6px -1px rgba(0,0,0,0.1)' }}>
              <div style={{ height: '56px', width: '56px', borderRadius: '50%', background: '#d1fae5', color: '#059669', display: 'grid', placeItems: 'center', margin: '0 auto 1rem', fontSize: '1.5rem' }}>✓</div>
              <h2 style={{ margin: 0 }}>Extraction Complete</h2>
              <p style={{ color: '#4b5563', margin: '0.5rem 0 1.5rem' }}>Processed successfully. Download in your preferred format below:</p>
              
              <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'center', flexWrap: 'wrap' }}>
                <button onClick={() => handleDownload('TXT')} style={{ background: '#3b82f6', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download TXT</button>
                <button onClick={() => handleDownload('DOCX')} style={{ background: '#1e293b', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download DOCX</button>
                <button onClick={() => handleDownload('PDF')} style={{ background: '#ef4444', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download PDF</button>
                <button onClick={() => handleDownload('XLSX')} style={{ background: '#10b981', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download XLSX</button>
              </div>
              
              <button onClick={clearAll} style={{ marginTop: '1.5rem', background: 'none', border: 0, color: '#ef4444', fontWeight: 'bold', cursor: 'pointer' }}>Start Over</button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '320px 1fr', gap: '2rem' }}>
              <div style={{ background: '#fff', borderRadius: '1rem', padding: '1.5rem', border: '1px solid #e2e8f0', maxHeight: '450px', overflowY: 'auto' }}>
                <h3 style={{ marginTop: 0, marginBottom: '1rem' }}>Results List</h3>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                  {results.map((rec, i) => (
                    <div key={i} onClick={() => setSelectedRecordIndex(i)} style={{ border: `1px solid ${selectedRecordIndex === i ? '#3b82f6' : '#e2e8f0'}`, background: selectedRecordIndex === i ? '#f0f7ff' : '#fff', padding: '0.75rem', borderRadius: '0.5rem', cursor: 'pointer' }}>
                      <div style={{ fontWeight: 'bold', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{rec.file}</div>
                      <div style={{ fontSize: '0.8rem', color: '#64748b' }}>Page {rec.page || 1} • {rec.status}</div>
                    </div>
                  ))}
                </div>
              </div>

              <div style={{ background: '#fff', borderRadius: '1rem', padding: '1.5rem', border: '1px solid #e2e8f0' }}>
                <h3 style={{ marginTop: 0, marginBottom: '1rem' }}>Extracted Workspace</h3>
                <textarea value={results[selectedRecordIndex]?.text || ''} onChange={e => {
                  const updated = [...results];
                  updated[selectedRecordIndex].text = e.target.value;
                  setResults(updated);
                }} style={{ width: '100%', minHeight: '300px', padding: '1rem', border: '1px solid #cbd5e1', borderRadius: '0.5rem', fontFamily: 'monospace', resize: 'vertical' }} />
              </div>
            </div>
          </div>
        )}

        {/* AI Success/Result view dashboard */}
        {aiResults.length > 0 && !processing && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '2rem' }}>
            <div style={{ background: '#fff', borderRadius: '1.5rem', padding: '2rem', textAlign: 'center', boxShadow: '0 4px 6px -1px rgba(0,0,0,0.1)' }}>
              <div style={{ height: '56px', width: '56px', borderRadius: '50%', background: '#f3e8ff', color: '#7c3aed', display: 'grid', placeItems: 'center', margin: '0 auto 1rem', fontSize: '1.5rem' }}>✨</div>
              <h2 style={{ margin: 0 }}>AI Recognition Dashboard Complete</h2>
              <p style={{ color: '#4b5563', margin: '0.5rem 0 1.5rem' }}>Successfully extracted visual attributes, labels, descriptions & transcriptions.</p>
              
              <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'center' }}>
                <button onClick={() => handleDownload('TXT')} style={{ background: '#7c3aed', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download TXT Report</button>
                <button onClick={() => handleDownload('DOCX')} style={{ background: '#1e293b', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download DOCX</button>
                <button onClick={() => handleDownload('PDF')} style={{ background: '#ef4444', color: 'white', border: 0, padding: '0.75rem 1.5rem', borderRadius: '0.5rem', fontWeight: 'bold', cursor: 'pointer' }}>Download PDF</button>
              </div>
              
              <button onClick={clearAll} style={{ marginTop: '1.5rem', background: 'none', border: 0, color: '#ef4444', fontWeight: 'bold', cursor: 'pointer' }}>Start Over</button>
            </div>

            {aiResults.map((item, idx) => (
              <div key={idx} style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: '1rem', padding: '2rem', display: 'grid', gridTemplateColumns: '300px 1fr', gap: '2.5rem' }}>
                <div>
                  <div style={{ height: '220px', background: '#f8fafc', borderRadius: '0.75rem', overflow: 'hidden', display: 'grid', placeItems: 'center', border: '1px solid #e2e8f0' }}>
                    {item.preview ? <img src={item.preview} style={{ width: '100%', height: '100%', objectFit: 'contain' }} /> : '🖼️'}
                  </div>
                  <h3 style={{ margin: '1rem 0 0.25rem' }}>{item.name}</h3>
                  <span style={{ display: 'inline-block', background: '#f3e8ff', color: '#7c3aed', fontSize: '0.8rem', fontWeight: 'bold', padding: '0.25rem 0.75rem', borderRadius: '99px' }}>
                    {item.ai?.category || 'General'}
                  </span>
                </div>

                <div>
                  {item.err ? (
                    <p style={{ color: '#ef4444' }}>{item.err}</p>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
                      <div>
                        <h4 style={{ margin: '0 0 0.25rem', color: '#64748b', fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Summary</h4>
                        <p style={{ fontSize: '1.25rem', fontWeight: 'bold', margin: 0 }}>{item.ai?.summary}</p>
                      </div>
                      <div>
                        <h4 style={{ margin: '0 0 0.25rem', color: '#64748b', fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Description</h4>
                        <p style={{ margin: 0, color: '#334155', lineHeight: 1.6 }}>{item.ai?.detailed_description}</p>
                      </div>
                      {item.ai?.objects && (
                        <div>
                          <h4 style={{ margin: '0 0 0.5rem', color: '#64748b', fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Objects Detected</h4>
                          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                            {item.ai.objects.map((obj: string, i: number) => (
                              <span key={i} style={{ background: '#f1f5f9', border: '1px solid #e2e8f0', borderRadius: '0.5rem', padding: '0.25rem 0.75rem', fontSize: '0.85rem' }}>{obj}</span>
                            ))}
                          </div>
                        </div>
                      )}
                      {item.ai?.visible_text && (
                        <div>
                          <h4 style={{ margin: '0 0 0.5rem', color: '#64748b', fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Transcribed Text</h4>
                          <pre style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: '0.5rem', padding: '1rem', margin: 0, fontFamily: 'monospace', whiteSpace: 'pre-wrap', maxHeight: '200px', overflowY: 'auto' }}>
                            {item.ai.visible_text}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );

  function pick() {
    document.getElementById('file-picker')?.click();
  }
}
