'use client';

import React, { useState, useEffect } from 'react';

export default function Home() {
  const [status, setStatus] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const API_URL = process.env.NEXT_PUBLIC_API_URL || '';

  useEffect(() => {
    fetch(`${API_URL}/api/status`)
      .then((res) => {
        if (!res.ok) throw new Error('Could not connect to backend');
        return res.json();
      })
      .then((data) => {
        setStatus(data);
        setLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setLoading(false);
      });
  }, [API_URL]);

  return (
    <main style={{ padding: '2rem', maxWidth: '800px', margin: '0 auto' }}>
      <div style={{
        background: 'white',
        borderRadius: '1rem',
        padding: '2.5rem',
        boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)'
      }}>
        <h1 style={{ margin: '0 0 0.5rem', fontSize: '2.25rem', fontWeight: 800 }}>🔍 DocuLens</h1>
        <p style={{ color: '#64748b', fontSize: '1.125rem', marginTop: 0 }}>React Frontend Connection Console</p>
        <hr style={{ border: '0', borderTop: '1px solid #e2e8f0', margin: '1.5rem 0' }} />

        {loading && <p>Connecting to FastAPI Backend Engine...</p>}
        
        {error && (
          <div style={{ padding: '1rem', background: '#fef2f2', color: '#991b1b', borderRadius: '0.5rem' }}>
            <strong>⚠️ Connection Error:</strong> {error}
          </div>
        )}

        {status && (
          <div>
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '1.5rem' }}>
              <span style={{
                height: '10px',
                width: '10px',
                backgroundColor: '#10b981',
                borderRadius: '50%'
              }}></span>
              <span style={{ fontWeight: 'bold', color: '#047857' }}>Backend Active</span>
            </div>
            <p><strong>App Version:</strong> {status.version}</p>
            <p><strong>GPU Enabled:</strong> {status.gpu ? '✅ Yes' : '❌ No (CPU mode)'}</p>
            <p><strong>Installed Languages:</strong> {status.languages?.map((l: any) => l.name).join(', ') || 'None'}</p>
          </div>
        )}
      </div>
    </main>
  );
}