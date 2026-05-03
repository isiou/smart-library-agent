import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.utils.chunker import chunk_text

class DocumentService:
    @staticmethod
    def extract_text_from_pdf(file_path: str) -> str:
        reader = PdfReader(file_path)
        text_parts = []
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
        return "\n\n".join(text_parts)

    @staticmethod
    def scrape_wechat_url(url: str) -> str:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        try:
            with requests.get(url, headers=headers, timeout=(10, 30)) as resp:
                resp.raise_for_status()
                resp.encoding = "utf-8"
                html_text = resp.text
        except requests.RequestException as e:
            raise ValueError(f"无法访问公众号文章: {e!s}") from e

        soup = BeautifulSoup(html_text, "lxml")

        content_elem = soup.find("div", id="js_content")
        if content_elem:
            return content_elem.get_text(separator="\n")

        meta = soup.find("meta", property="og:title")
        title = meta.get("content") if meta else ""
        for script in soup(["script", "style"]):
            script.decompose()
        text = soup.get_text(separator="\n")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return title + "\n" + "\n".join(lines) if title else "\n".join(lines)

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        return chunk_text(text, chunk_size, chunk_overlap)
