#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
NewsFlow – Dashboard de noticias con imágenes garantizadas.
Fuentes: BBC (Tecnología, Política, Mundo), TechCrunch, Hacker News.
Interfaz profesional con tema oscuro/claro, filtros, skeleton loading y más.
"""

from flask import Flask, render_template_string, redirect, url_for
import requests
from bs4 import BeautifulSoup
import feedparser
from datetime import datetime, timedelta
import threading
import re
from urllib.parse import urljoin, urlparse

app = Flask(__name__)

# ----------------------------------------------------------------------
# Cachés
# ----------------------------------------------------------------------
cache = {
    'bbc_tech': {'data': None, 'timestamp': None},
    'bbc_politics': {'data': None, 'timestamp': None},
    'bbc_world': {'data': None, 'timestamp': None},
    'techcrunch': {'data': None, 'timestamp': None},
    'hackernews': {'data': None, 'timestamp': None},
}
og_image_cache = {}
CACHE_DURATION = timedelta(minutes=10)
lock = threading.Lock()


# ----------------------------------------------------------------------
# Funciones auxiliares
# ----------------------------------------------------------------------
def clean_description(text, max_len=200):
    text = re.sub(r'<.*?>', '', text)
    if len(text) > max_len:
        text = text[:max_len] + '...'
    return text


def fetch_image_from_url(url, timeout=3):
    """Obtiene la mejor imagen desde una URL, con caché."""
    if url in og_image_cache:
        return og_image_cache[url]
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (compatible; NewsDashboard/1.0)'}
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            og_image_cache[url] = None
            return None
        soup = BeautifulSoup(resp.text, 'html.parser')
        # 1. og:image
        og = soup.find('meta', property='og:image')
        if og and og.get('content'):
            img = og['content']
            if img.startswith('/'):
                img = urljoin(url, img)
            og_image_cache[url] = img
            return img
        # 2. Primera imagen no icono
        for img_tag in soup.find_all('img'):
            src = img_tag.get('src')
            if not src:
                continue
            src = urljoin(url, src)
            if 'icon' not in src.lower() and 'logo' not in src.lower():
                og_image_cache[url] = src
                return src
    except Exception:
        pass
    og_image_cache[url] = None
    return None


# ----------------------------------------------------------------------
# Scrapers
# ----------------------------------------------------------------------
def parse_rss_feed(url, source_name, category, max_items=12):
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; NewsDashboard/1.0)'}
    feed = feedparser.parse(url)
    articles = []
    for entry in feed.entries[:max_items]:
        # Imagen desde RSS
        image_url = None
        if 'media_content' in entry:
            for media in entry.media_content:
                if 'image' in media.get('type', ''):
                    image_url = media['url']
                    break
        if not image_url and 'media_thumbnail' in entry:
            image_url = entry.media_thumbnail[0]['url']
        if not image_url and 'enclosures' in entry:
            for enc in entry.enclosures:
                if 'image' in enc.get('type', ''):
                    image_url = enc['href']
                    break
        description = entry.get('summary', 'Sin descripción')
        description = clean_description(description)
        articles.append({
            'title': entry.title,
            'link': entry.link,
            'published': entry.get('published', ''),
            'image': image_url,
            'description': description,
            'source': source_name,
            'category': category
        })
    return articles


def fetch_bbc_tech():
    return parse_rss_feed('http://feeds.bbci.co.uk/news/technology/rss.xml',
                          'BBC News', 'Tecnología')


def fetch_bbc_politics():
    return parse_rss_feed('http://feeds.bbci.co.uk/news/politics/rss.xml',
                          'BBC News', 'Política')


def fetch_bbc_world():
    return parse_rss_feed('http://feeds.bbci.co.uk/news/world/rss.xml',
                          'BBC News', 'Mundo')


def fetch_techcrunch():
    return parse_rss_feed('https://techcrunch.com/feed/',
                          'TechCrunch', 'Tecnología')


def fetch_hackernews():
    url = 'https://news.ycombinator.com/'
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; NewsDashboard/1.0)'}
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, 'html.parser')
    articles = []
    for item in soup.select('tr.athing')[:12]:
        title_element = item.select_one('span.titleline > a')
        if not title_element:
            continue
        title = title_element.text
        link = title_element.get('href', '')
        if link.startswith('item?'):
            link = 'https://news.ycombinator.com/' + link
        domain = ''
        if link.startswith('http'):
            try:
                domain = urlparse(link).netloc.replace('www.', '')
            except:
                pass
        description = f'Noticia en {domain}' if domain else 'Noticia de Hacker News'
        articles.append({
            'title': title,
            'link': link,
            'published': '',
            'image': None,
            'description': description,
            'source': 'Hacker News',
            'category': 'Tecnología'
        })
    return articles


# ----------------------------------------------------------------------
# Caché genérico
# ----------------------------------------------------------------------
def get_cached_data(source, fetcher):
    with lock:
        now = datetime.now()
        entry = cache[source]
        if entry['data'] is None or (now - entry['timestamp']) > CACHE_DURATION:
            try:
                entry['data'] = fetcher()
                entry['timestamp'] = now
            except Exception as e:
                print(f"Error obteniendo {source}: {e}")
                if entry['data'] is None:
                    entry['data'] = []
        return entry['data']


# ----------------------------------------------------------------------
# Rutas
# ----------------------------------------------------------------------
@app.route('/')
def index():
    bbc_tech = get_cached_data('bbc_tech', fetch_bbc_tech)
    bbc_politics = get_cached_data('bbc_politics', fetch_bbc_politics)
    bbc_world = get_cached_data('bbc_world', fetch_bbc_world)
    techcrunch = get_cached_data('techcrunch', fetch_techcrunch)
    hackernews = get_cached_data('hackernews', fetch_hackernews)

    all_news = bbc_tech + bbc_politics + bbc_world + techcrunch + hackernews

    # ✅ GARANTIZAR IMAGEN para todas las noticias sin imagen
    for article in all_news:
        if not article['image']:
            found = fetch_image_from_url(article['link'], timeout=3)
            if found:
                article['image'] = found

    # Ordenar por fecha descendente
    def parse_date(item):
        try:
            return datetime.strptime(item['published'], '%a, %d %b %Y %H:%M:%S %Z')
        except:
            return datetime.min

    all_news.sort(key=lambda x: parse_date(x), reverse=True)

    now = datetime.now().strftime('%d/%m/%Y %H:%M')
    return render_template_string(HTML_TEMPLATE, news=all_news, last_update=now)


@app.route('/refresh')
def refresh():
    with lock:
        for key in cache:
            cache[key]['data'] = None
            cache[key]['timestamp'] = None
    return redirect(url_for('index'))


# ----------------------------------------------------------------------
# Plantilla HTML mejorada (profesional, con tema oscuro/claro, filtros, skeleton)
# ----------------------------------------------------------------------
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=yes">
    <title>NewsFlow · Agregador profesional de noticias</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <link href="https://fonts.googleapis.com/css2?family=Inter:opsz,wght@14..32,300;14..32,400;14..32,500;14..32,600;14..32,700&display=swap" rel="stylesheet">
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        :root {
            --bg-gradient-start: #f8fafc;
            --bg-gradient-end: #e2e8f0;
            --card-bg: rgba(255, 255, 255, 0.95);
            --text-primary: #0f172a;
            --text-secondary: #475569;
            --border-color: #e2e8f0;
            --shadow-sm: 0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.02);
            --shadow-hover: 0 20px 30px -12px rgba(0, 0, 0, 0.15);
            --accent: #4f46e5;
            --accent-hover: #6366f1;
            --filter-bg: white;
            --placeholder-bg: #f1f5f9;
        }

        body.dark {
            --bg-gradient-start: #0f172a;
            --bg-gradient-end: #1e293b;
            --card-bg: rgba(30, 41, 59, 0.95);
            --text-primary: #f1f5f9;
            --text-secondary: #cbd5e1;
            --border-color: #334155;
            --filter-bg: #1e293b;
            --placeholder-bg: #334155;
        }

        body {
            font-family: 'Inter', sans-serif;
            background: linear-gradient(145deg, var(--bg-gradient-start) 0%, var(--bg-gradient-end) 100%);
            color: var(--text-primary);
            transition: background 0.3s, color 0.2s;
            min-height: 100vh;
        }

        /* Navbar */
        .navbar-custom {
            background: rgba(15, 23, 42, 0.85);
            backdrop-filter: blur(12px);
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.1);
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        .navbar-brand {
            font-weight: 800;
            font-size: 1.8rem;
            letter-spacing: -1px;
            background: linear-gradient(135deg, #fff, #a5b4fc);
            -webkit-background-clip: text;
            background-clip: text;
            color: transparent;
        }
        .theme-toggle {
            background: rgba(255,255,255,0.15);
            border: none;
            border-radius: 40px;
            padding: 0.4rem 1rem;
            color: white;
            font-weight: 500;
            transition: all 0.2s;
        }
        .theme-toggle:hover {
            background: rgba(255,255,255,0.3);
            transform: scale(1.02);
        }
        .refresh-btn {
            background: rgba(255,255,255,0.12);
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 40px;
            padding: 0.4rem 1.2rem;
            color: white;
            font-weight: 600;
            transition: all 0.2s;
        }
        .refresh-btn:hover {
            background: var(--accent);
            border-color: var(--accent);
            transform: translateY(-1px);
        }

        /* Filtros */
        .filters-section {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            margin: 2rem 0 1.5rem;
            background: var(--filter-bg);
            padding: 0.8rem 1.2rem;
            border-radius: 60px;
            backdrop-filter: blur(4px);
            box-shadow: var(--shadow-sm);
        }
        .filter-group {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
        }
        .filter-btn {
            background: transparent;
            border: 1px solid var(--border-color);
            border-radius: 40px;
            padding: 0.4rem 1.2rem;
            font-weight: 500;
            color: var(--text-secondary);
            transition: all 0.2s;
            cursor: pointer;
        }
        .filter-btn.active {
            background: var(--accent);
            border-color: var(--accent);
            color: white;
        }
        .filter-btn:hover:not(.active) {
            border-color: var(--accent);
            color: var(--accent);
        }
        .stats-badge {
            font-size: 0.85rem;
            background: rgba(79, 70, 229, 0.1);
            padding: 0.3rem 1rem;
            border-radius: 40px;
            color: var(--accent);
            font-weight: 600;
        }

        /* Grid de noticias */
        .news-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
            gap: 1.8rem;
            padding-bottom: 3rem;
        }
        .news-card {
            background: var(--card-bg);
            backdrop-filter: blur(2px);
            border-radius: 1.5rem;
            overflow: hidden;
            box-shadow: var(--shadow-sm);
            transition: all 0.3s cubic-bezier(0.2, 0, 0, 1);
            border: 1px solid var(--border-color);
            display: flex;
            flex-direction: column;
            opacity: 0;
            transform: translateY(20px);
            animation: fadeInUp 0.4s forwards;
        }
        @keyframes fadeInUp {
            to { opacity: 1; transform: translateY(0); }
        }
        .news-card:hover {
            transform: translateY(-6px);
            box-shadow: var(--shadow-hover);
        }
        .card-img-wrapper {
            position: relative;
            width: 100%;
            height: 200px;
            overflow: hidden;
            background: var(--placeholder-bg);
        }
        .card-img-wrapper img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            transition: transform 0.5s ease;
        }
        .news-card:hover .card-img-wrapper img {
            transform: scale(1.05);
        }
        .placeholder-img {
            display: flex;
            align-items: center;
            justify-content: center;
            height: 100%;
            font-size: 3rem;
            color: white;
            background: linear-gradient(135deg, #4f46e5, #7c3aed);
        }
        .category-badge {
            position: absolute;
            top: 12px;
            right: 12px;
            background: rgba(0, 0, 0, 0.7);
            backdrop-filter: blur(8px);
            padding: 0.25rem 0.8rem;
            border-radius: 30px;
            font-size: 0.7rem;
            font-weight: 600;
            color: white;
            letter-spacing: 0.3px;
        }
        .card-body {
            padding: 1.3rem;
            flex: 1;
            display: flex;
            flex-direction: column;
        }
        .source-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 0.7rem;
        }
        .source-badge {
            font-size: 0.7rem;
            font-weight: 700;
            padding: 0.2rem 0.7rem;
            border-radius: 30px;
            background: #eef2ff;
            color: #4338ca;
        }
        body.dark .source-badge {
            background: #2d3a5e;
            color: #a5b4fc;
        }
        .source-badge.hn { background: #ffedd5; color: #c2410c; }
        body.dark .source-badge.hn { background: #7c2d12; color: #fed7aa; }
        .reading-time {
            font-size: 0.7rem;
            color: var(--text-secondary);
            display: flex;
            align-items: center;
            gap: 0.3rem;
        }
        .card-title {
            font-size: 1.1rem;
            font-weight: 700;
            line-height: 1.4;
            margin: 0.5rem 0 0.6rem;
        }
        .card-title a {
            text-decoration: none;
            color: var(--text-primary);
            transition: color 0.2s;
        }
        .card-title a:hover {
            color: var(--accent);
        }
        .card-description {
            color: var(--text-secondary);
            font-size: 0.85rem;
            line-height: 1.45;
            margin-bottom: 1rem;
            display: -webkit-box;
            -webkit-line-clamp: 3;
            -webkit-box-orient: vertical;
            overflow: hidden;
        }
        .card-footer {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-top: auto;
            padding-top: 0.8rem;
            border-top: 1px solid var(--border-color);
            font-size: 0.7rem;
            color: var(--text-secondary);
        }
        .share-btn {
            background: none;
            border: none;
            color: var(--text-secondary);
            transition: color 0.2s;
            cursor: pointer;
        }
        .share-btn:hover {
            color: var(--accent);
        }

        /* Skeleton loading */
        .skeleton-card {
            background: var(--card-bg);
            border-radius: 1.5rem;
            overflow: hidden;
            border: 1px solid var(--border-color);
        }
        .skeleton-img {
            height: 200px;
            background: linear-gradient(110deg, var(--placeholder-bg) 8%, #e2e8f0 18%, var(--placeholder-bg) 33%);
            background-size: 200% 100%;
            animation: shimmer 1.2s linear infinite;
        }
        @keyframes shimmer {
            to { background-position: -200% 0; }
        }
        .skeleton-text {
            margin: 1rem;
        }
        .skeleton-text div {
            height: 12px;
            background: var(--placeholder-bg);
            margin-bottom: 10px;
            border-radius: 8px;
        }
        .skeleton-text div:last-child { width: 60%; }

        /* Footer */
        .footer {
            text-align: center;
            padding: 1.5rem;
            border-top: 1px solid var(--border-color);
            margin-top: 2rem;
            color: var(--text-secondary);
            font-size: 0.8rem;
        }

        @media (max-width: 768px) {
            .filters-section { flex-direction: column; align-items: stretch; border-radius: 1.5rem; }
            .filter-group { justify-content: center; }
            .news-grid { grid-template-columns: 1fr; gap: 1.2rem; }
        }
    </style>
</head>
<body>
    <nav class="navbar navbar-custom navbar-expand-lg sticky-top">
        <div class="container">
            <span class="navbar-brand"><i class="fas fa-rss me-2"></i>NewsFlow</span>
            <div class="d-flex gap-2">
                <button id="themeToggle" class="theme-toggle"><i class="fas fa-moon"></i> <span id="themeText">Oscuro</span></button>
                <a href="{{ url_for('refresh') }}" class="refresh-btn"><i class="fas fa-sync-alt me-1"></i> Actualizar</a>
            </div>
        </div>
    </nav>

    <div class="container">
        <div class="filters-section">
            <div class="filter-group" id="categoryFilters">
                <button class="filter-btn active" data-filter="category" data-value="Todas">Todas</button>
                <button class="filter-btn" data-filter="category" data-value="Tecnología">Tecnología</button>
                <button class="filter-btn" data-filter="category" data-value="Política">Política</button>
                <button class="filter-btn" data-filter="category" data-value="Mundo">Mundo</button>
            </div>
            <div class="filter-group" id="sourceFilters">
                <button class="filter-btn active" data-filter="source" data-value="Todas">Todas</button>
                <button class="filter-btn" data-filter="source" data-value="BBC News">BBC News</button>
                <button class="filter-btn" data-filter="source" data-value="TechCrunch">TechCrunch</button>
                <button class="filter-btn" data-filter="source" data-value="Hacker News">Hacker News</button>
            </div>
            <div class="stats-badge" id="statsCount"><i class="far fa-newspaper"></i> <span>0</span> noticias</div>
        </div>

        <div class="news-grid" id="newsGrid">
            <!-- Skeleton loading se muestra mientras se carga -->
        </div>
        <div class="footer">
            <i class="far fa-clock"></i> Última actualización: {{ last_update }} | Datos en tiempo real desde 4 fuentes
        </div>
    </div>

    <script>
        // ========== TEMAS ==========
        const themeToggle = document.getElementById('themeToggle');
        const themeText = document.getElementById('themeText');
        const setTheme = (dark) => {
            if (dark) {
                document.body.classList.add('dark');
                localStorage.setItem('theme', 'dark');
                themeText.innerText = 'Claro';
                themeToggle.innerHTML = '<i class="fas fa-sun"></i> <span>Claro</span>';
            } else {
                document.body.classList.remove('dark');
                localStorage.setItem('theme', 'light');
                themeText.innerText = 'Oscuro';
                themeToggle.innerHTML = '<i class="fas fa-moon"></i> <span>Oscuro</span>';
            }
        };
        const savedTheme = localStorage.getItem('theme');
        if (savedTheme === 'dark') setTheme(true);
        else if (savedTheme === 'light') setTheme(false);
        else setTheme(window.matchMedia('(prefers-color-scheme: dark)').matches);
        themeToggle.addEventListener('click', () => setTheme(!document.body.classList.contains('dark')));

        // ========== DATOS DE NOTICIAS (inyectados desde Flask) ==========
        const rawNews = {{ news | tojson }};
        let activeCategory = "Todas";
        let activeSource = "Todas";

        // Función para calcular tiempo de lectura (aprox 200 palabras/min)
        function readingTime(title) {
            const words = title.split(/\\s+/).length;
            const minutes = Math.max(1, Math.ceil(words / 200));
            return `${minutes} min`;
        }

        // Formatear fecha relativa
        function timeAgo(dateStr) {
            if (!dateStr) return "Sin fecha";
            try {
                const pubDate = new Date(dateStr);
                if (isNaN(pubDate)) return "Fecha desconocida";
                const now = new Date();
                const diffMs = now - pubDate;
                const diffMins = Math.floor(diffMs / 60000);
                if (diffMins < 1) return "hace un momento";
                if (diffMins < 60) return `hace ${diffMins} min`;
                const diffHours = Math.floor(diffMins / 60);
                if (diffHours < 24) return `hace ${diffHours} h`;
                const diffDays = Math.floor(diffHours / 24);
                if (diffDays === 1) return "hace 1 día";
                return `hace ${diffDays} días`;
            } catch(e) { return "Fecha desconocida"; }
        }

        // Función para obtener favicon de la fuente
        function getFavicon(source) {
            if (source === "BBC News") return "https://www.bbc.com/favicon.ico";
            if (source === "TechCrunch") return "https://techcrunch.com/favicon.ico";
            if (source === "Hacker News") return "https://news.ycombinator.com/favicon.ico";
            return "";
        }

        // Renderizar tarjetas con filtros aplicados
        function renderNews() {
            const grid = document.getElementById('newsGrid');
            const filtered = rawNews.filter(item => {
                if (activeCategory !== "Todas" && item.category !== activeCategory) return false;
                if (activeSource !== "Todas" && item.source !== activeSource) return false;
                return true;
            });
            document.getElementById('statsCount').innerHTML = `<i class="far fa-newspaper"></i> ${filtered.length} noticias`;

            if (filtered.length === 0) {
                grid.innerHTML = `<div class="text-center py-5"><i class="fas fa-search fa-3x text-muted"></i><p class="mt-3">No hay noticias con esos filtros.</p></div>`;
                return;
            }

            let html = '';
            filtered.forEach((item, idx) => {
                const imgHtml = item.image 
                    ? `<img src="${item.image}" alt="${item.title.replace(/"/g, '&quot;')}" loading="lazy" onerror="this.onerror=null; this.parentNode.innerHTML='<div class=\\'placeholder-img\\'><i class=\\'fas fa-newspaper\\'></i></div>';">`
                    : `<div class="placeholder-img"><i class="fas fa-newspaper"></i></div>`;
                const sourceClass = item.source === 'Hacker News' ? 'hn' : '';
                const favicon = getFavicon(item.source);
                const timeRead = readingTime(item.title);
                const relativeDate = timeAgo(item.published);
                html += `
                    <div class="news-card" data-category="${item.category}" data-source="${item.source}" style="animation-delay: ${idx * 0.03}s">
                        <div class="card-img-wrapper">
                            ${imgHtml}
                            <span class="category-badge">${item.category}</span>
                        </div>
                        <div class="card-body">
                            <div class="source-row">
                                <span class="source-badge ${sourceClass}">
                                    <img src="${favicon}" style="width: 14px; height: 14px; margin-right: 4px; display: inline-block;" onerror="this.style.display='none'">
                                    ${item.source}
                                </span>
                                <span class="reading-time"><i class="far fa-clock"></i> ${timeRead}</span>
                            </div>
                            <h3 class="card-title"><a href="${item.link}" target="_blank" rel="noopener noreferrer">${item.title}</a></h3>
                            <p class="card-description">${item.description}</p>
                            <div class="card-footer">
                                <span><i class="far fa-calendar-alt"></i> ${relativeDate}</span>
                                <button class="share-btn" data-url="${item.link}" data-title="${item.title.replace(/"/g, '&quot;')}"><i class="fas fa-share-alt"></i></button>
                            </div>
                        </div>
                    </div>
                `;
            });
            grid.innerHTML = html;

            // Agregar eventos de compartir
            document.querySelectorAll('.share-btn').forEach(btn => {
                btn.addEventListener('click', (e) => {
                    e.preventDefault();
                    const url = btn.dataset.url;
                    const title = btn.dataset.title;
                    if (navigator.share) {
                        navigator.share({ title: title, url: url }).catch(() => {});
                    } else {
                        window.open(`https://twitter.com/intent/tweet?text=${encodeURIComponent(title)}&url=${encodeURIComponent(url)}`, '_blank');
                    }
                });
            });
        }

        // Configurar filtros
        function setupFilters() {
            const categoryBtns = document.querySelectorAll('#categoryFilters .filter-btn');
            const sourceBtns = document.querySelectorAll('#sourceFilters .filter-btn');

            categoryBtns.forEach(btn => {
                btn.addEventListener('click', () => {
                    categoryBtns.forEach(b => b.classList.remove('active'));
                    btn.classList.add('active');
                    activeCategory = btn.dataset.value;
                    renderNews();
                });
            });
            sourceBtns.forEach(btn => {
                btn.addEventListener('click', () => {
                    sourceBtns.forEach(b => b.classList.remove('active'));
                    btn.classList.add('active');
                    activeSource = btn.dataset.value;
                    renderNews();
                });
            });
        }

        // Mostrar skeleton loading inicial (solo por efecto visual, luego renderiza)
        function showSkeleton() {
            const grid = document.getElementById('newsGrid');
            let skeletons = '';
            for (let i = 0; i < 6; i++) {
                skeletons += `
                    <div class="skeleton-card">
                        <div class="skeleton-img"></div>
                        <div class="skeleton-text">
                            <div style="width: 40%;"></div>
                            <div style="width: 80%;"></div>
                            <div style="width: 100%;"></div>
                            <div style="width: 60%;"></div>
                        </div>
                    </div>
                `;
            }
            grid.innerHTML = skeletons;
        }

        // Inicializar
        showSkeleton();
        setTimeout(() => {
            renderNews();
            setupFilters();
        }, 300);
    </script>
    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
"""

# ----------------------------------------------------------------------
if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)