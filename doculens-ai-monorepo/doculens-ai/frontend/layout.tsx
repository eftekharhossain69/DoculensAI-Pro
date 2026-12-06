import React from 'react';

export const metadata = {
  title: 'DocuLens - AI & OCR Document Portal',
  description: 'OCR processing, Document translation, and AI recognition portal',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body style={{
        margin: 0,
        fontFamily: 'Inter, system-ui, sans-serif',
        backgroundColor: '#f8fafc',
        color: '#0f172a'
      }}>
        {children}
      </body>
    </html>
  );
}