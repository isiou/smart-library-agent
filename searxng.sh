docker run -d --name searxng `
    -p 8080:8080 `
    -v D:\searxng:/etc/searxng `
    searxng/searxng