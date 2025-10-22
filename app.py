from quart import Quart, request, jsonify, send_file
from quart_cors import cors
import yt_dlp
import os
import asyncio
import uuid
from datetime import datetime, timedelta
from pathlib import Path
import shutil

app = Quart(__name__)
app = cors(app, allow_origin="*")

# Настройки
DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)
MAX_QUEUE_SIZE = 5
MAX_QUALITY = 720
CLEANUP_HOURS = 2

# Данные
tasks = {}
queue = []
processing = None

# YouTube обход
YDL_BASE = {
    'quiet': True,
    'no_warnings': True,
    'nocheckcertificate': True,
    'extractor_args': {'youtube': {'player_client': ['android', 'web']}},
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36',
}

def get_platform(url):
    u = url.lower()
    if 'youtube.com' in u or 'youtu.be' in u:
        return 'youtube'
    if 'vk.com' in u or 'vkvideo.ru' in u:
        return 'vk'
    if 'instagram.com' in u:
        return 'instagram'
    return 'unknown'

def format_time(sec):
    if not sec:
        return "-"
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def format_bytes(b):
    for u in ['Б', 'КБ', 'МБ', 'ГБ']:
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} ТБ"

async def process_video(task_id, url, quality):
    global processing
    
    try:
        tasks[task_id]['status'] = 'processing'
        tasks[task_id]['progress'] = 10
        processing = task_id
        
        platform = get_platform(url)
        if platform == 'unknown':
            raise Exception("Неподдерживаемая платформа")
        
        tasks[task_id]['progress'] = 20
        
        actual_quality = min(quality, MAX_QUALITY)
        task_dir = DOWNLOAD_DIR / task_id
        task_dir.mkdir(exist_ok=True)
        
        opts = {
            **YDL_BASE,
            'format': f'bestvideo[height<={actual_quality}]+bestaudio/best[height<={actual_quality}]/best',
            'outtmpl': str(task_dir / '%(title)s.%(ext)s'),
        }
        
        tasks[task_id]['progress'] = 30
        
        loop = asyncio.get_event_loop()
        info = await loop.run_in_executor(None, lambda: download_sync(url, opts))
        
        tasks[task_id]['progress'] = 90
        
        files = list(task_dir.glob('*'))
        video_info = {
            'title': info.get('title', 'Видео'),
            'duration': format_time(info.get('duration', 0)),
            'quality': f"{actual_quality}p",
            'size': '-',
        }
        
        if files:
            file_path = files[0]
            file_size = file_path.stat().st_size
            video_info['size'] = format_bytes(file_size)
            tasks[task_id]['file_path'] = str(file_path)
        
        tasks[task_id]['video_info'] = video_info
        tasks[task_id]['status'] = 'completed'
        tasks[task_id]['progress'] = 100
        tasks[task_id]['completed_at'] = datetime.now()
        
    except Exception as e:
        tasks[task_id]['status'] = 'error'
        tasks[task_id]['error'] = str(e)
    
    finally:
        processing = None
        await process_queue()

def download_sync(url, opts):
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=True)

async def process_queue():
    global processing, queue
    
    if processing is None and queue:
        next_id = queue.pop(0)
        task = tasks.get(next_id)
        
        if task and task['status'] == 'queued':
            asyncio.create_task(process_video(next_id, task['url'], task['quality']))

async def cleanup_task():
    while True:
        try:
            now = datetime.now()
            for tid, task in list(tasks.items()):
                if task.get('completed_at'):
                    age = now - task['completed_at']
                    if age > timedelta(hours=CLEANUP_HOURS):
                        task_dir = DOWNLOAD_DIR / tid
                        if task_dir.exists():
                            shutil.rmtree(task_dir)
                        del tasks[tid]
        except:
            pass
        
        await asyncio.sleep(3600)

@app.before_serving
async def startup():
    asyncio.create_task(cleanup_task())

@app.route('/')
async def home():
    return jsonify({
        'status': 'ok',
        'message': 'Video Downloader API',
        'version': '1.0'
    })

@app.route('/api/download', methods=['POST'])
async def download():
    try:
        data = await request.get_json()
        url = data.get('url')
        quality = int(data.get('quality', 720))
        
        if not url:
            return jsonify({'error': 'URL required'}), 400
        
        if len(queue) >= MAX_QUEUE_SIZE:
            return jsonify({'error': 'Очередь заполнена'}), 429
        
        task_id = str(uuid.uuid4())
        
        tasks[task_id] = {
            'task_id': task_id,
            'url': url,
            'quality': quality,
            'status': 'queued',
            'progress': 0
        }
        
        queue.append(task_id)
        
        if processing is None:
            await process_queue()
        
        return jsonify({
            'task_id': task_id,
            'status': 'queued',
            'queue_position': len(queue)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/status/<task_id>')
async def status(task_id):
    task = tasks.get(task_id)
    
    if not task:
        return jsonify({'error': 'Задача не найдена'}), 404
    
    resp = {
        'task_id': task_id,
        'status': task['status'],
        'progress': task.get('progress', 0)
    }
    
    if task['status'] == 'queued' and task_id in queue:
        resp['queue_position'] = queue.index(task_id) + 1
    
    if task['status'] == 'completed':
        resp['video_info'] = task.get('video_info', {})
    
    if task['status'] == 'error':
        resp['error'] = task.get('error', 'Ошибка')
    
    return jsonify(resp)

@app.route('/api/download/<task_id>')
async def get_file(task_id):
    task = tasks.get(task_id)
    
    if not task:
        return jsonify({'error': 'Задача не найдена'}), 404
    
    if task['status'] != 'completed':
        return jsonify({'error': 'Видео не готово'}), 400
    
    file_path = task.get('file_path')
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'Файл не найден'}), 404
    
    return await send_file(file_path, as_attachment=True)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

