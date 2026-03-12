from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_cors import CORS
import cv2
import numpy as np
from datetime import datetime
import base64
import os
from werkzeug.security import generate_password_hash, check_password_hash
import json
import requests
from deepface import DeepFace
import random
import sqlite3
from contextlib import contextmanager

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-this-in-production'
CORS(app)

# Database Configuration
DATABASE = 'soulsync.db'

# OAuth Configuration
OAUTH_CLIENT_ID = 'fe888f1a'
OAUTH_CLIENT_SECRET = '48ec96709cf5228861608c7580bc51a3'
OAUTH_REDIRECT_URI = 'http://localhost:5000/oauth/callback'
OAUTH_AUTHORIZATION_URL = 'https://devportal.jamendo.com/oauth/authorize'
OAUTH_TOKEN_URL = 'https://devportal.jamendo.com/oauth/token'
OAUTH_USER_INFO_URL = 'https://devportal.jamendo.com/api/user'

# Jamendo API Configuration
JAMENDO_API_BASE = 'https://api.jamendo.com/v3.0'

# Emotion to music search queries
EMOTION_MUSIC_MAPPING = {
    'happy': ['happy', 'upbeat', 'party', 'dance', 'cheerful', 'energetic', 'fun', 'celebration'],
    'sad': ['sad', 'emotional', 'melancholic', 'heartbreak', 'lonely', 'tears', 'blue'],
    'angry': ['rock', 'metal', 'intense', 'powerful', 'aggressive', 'rage'],
    'fear': ['calm', 'peaceful', 'soothing', 'relaxing', 'meditation', 'ambient'],
    'surprise': ['exciting', 'energetic', 'pop', 'electronic', 'fun'],
    'disgust': ['chill', 'lofi', 'smooth', 'mellow', 'indie'],
    'neutral': ['focus', 'study', 'ambient', 'instrumental', 'lofi', 'chill']
}

# ===================== Database Functions =====================

@contextmanager
def get_db():
    """Context manager for database connections"""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def init_db():
    """Initialize the database with required tables"""
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Users table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT NOT NULL,
                password TEXT,
                oauth_provider TEXT,
                oauth_token TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Emotion history table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS emotion_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                emotion TEXT NOT NULL,
                emotion_scores TEXT NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')
        
        # Music history table (optional - tracks what music was played)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS music_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                emotion TEXT NOT NULL,
                track_title TEXT,
                track_artist TEXT,
                track_source TEXT,
                played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')
        
        # Create indexes for better performance
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_emotion_history_user 
            ON emotion_history(user_id, timestamp DESC)
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_music_history_user 
            ON music_history(user_id, played_at DESC)
        ''')
        
        conn.commit()
        print("✅ Database initialized successfully")

def get_user_by_username(username):
    """Get user by username"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE username = ?', (username,))
        return cursor.fetchone()

def get_user_by_id(user_id):
    """Get user by ID"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
        return cursor.fetchone()

def create_user(username, email, password=None, oauth_provider=None, oauth_token=None):
    """Create a new user"""
    with get_db() as conn:
        cursor = conn.cursor()
        
        if password:
            password_hash = generate_password_hash(password)
        else:
            password_hash = None
        
        cursor.execute('''
            INSERT INTO users (username, email, password, oauth_provider, oauth_token)
            VALUES (?, ?, ?, ?, ?)
        ''', (username, email, password_hash, oauth_provider, oauth_token))
        
        return cursor.lastrowid

def save_emotion_history(user_id, emotion, emotion_scores):
    """Save emotion detection to history"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO emotion_history (user_id, emotion, emotion_scores)
            VALUES (?, ?, ?)
        ''', (user_id, emotion, json.dumps(emotion_scores)))
        
        return cursor.lastrowid

def get_last_emotion(user_id):
    """Get the last detected emotion for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT emotion FROM emotion_history
            WHERE user_id = ?
            ORDER BY timestamp DESC
            LIMIT 1
        ''', (user_id,))
        
        result = cursor.fetchone()
        return result['emotion'] if result else None

def get_user_emotion_history(user_id, limit=50):
    """Get user's emotion history"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT emotion, emotion_scores, timestamp
            FROM emotion_history
            WHERE user_id = ?
            ORDER BY timestamp DESC
            LIMIT ?
        ''', (user_id, limit))
        
        history = []
        for row in cursor.fetchall():
            history.append({
                'emotion': row['emotion'],
                'scores': json.loads(row['emotion_scores']),
                'timestamp': row['timestamp']
            })
        
        return history

def get_emotion_analytics(user_id):
    """Get analytics for user's emotions"""
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Total sessions
        cursor.execute('''
            SELECT COUNT(*) as total FROM emotion_history WHERE user_id = ?
        ''', (user_id,))
        total_sessions = cursor.fetchone()['total']
        
        # Emotion counts
        cursor.execute('''
            SELECT emotion, COUNT(*) as count
            FROM emotion_history
            WHERE user_id = ?
            GROUP BY emotion
        ''', (user_id,))
        
        emotion_counts = {}
        for row in cursor.fetchall():
            emotion_counts[row['emotion']] = row['count']
        
        # Most recent emotion
        cursor.execute('''
            SELECT emotion FROM emotion_history
            WHERE user_id = ?
            ORDER BY timestamp DESC
            LIMIT 1
        ''', (user_id,))
        
        recent = cursor.fetchone()
        recent_emotion = recent['emotion'] if recent else 'None'
        
        return {
            'total_sessions': total_sessions,
            'emotion_counts': emotion_counts,
            'recent_emotion': recent_emotion
        }

def save_music_play(user_id, emotion, track_title, track_artist, track_source):
    """Save music play history"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO music_history (user_id, emotion, track_title, track_artist, track_source)
            VALUES (?, ?, ?, ?, ?)
        ''', (user_id, emotion, track_title, track_artist, track_source))

# ===================== DeepFace Model Download =====================

def download_models():
    """Download DeepFace models on first run"""
    print("\n" + "="*60)
    print("📄 CHECKING DEEPFACE MODELS...")
    print("="*60)
    
    try:
        dummy_img = np.zeros((224, 224, 3), dtype=np.uint8)
        print("📥 Downloading emotion detection models (this may take a few minutes)...")
        print("   Models will be cached for future use.")
        
        DeepFace.analyze(
            dummy_img, 
            actions=['emotion'], 
            enforce_detection=False,
            silent=True
        )
        
        print("✅ All models downloaded successfully!")
        print("="*60 + "\n")
        return True
        
    except Exception as e:
        print(f"⚠️ Model download info: {str(e)}")
        print("   Models will be downloaded on first emotion detection.")
        print("="*60 + "\n")
        return False

# ===================== OAuth Routes =====================

@app.route('/oauth/login')
def oauth_login():
    """Redirect user to OAuth provider for authentication"""
    params = {
        'client_id': OAUTH_CLIENT_ID,
        'redirect_uri': OAUTH_REDIRECT_URI,
        'response_type': 'code',
        'scope': 'read'
    }
    
    auth_url = f"{OAUTH_AUTHORIZATION_URL}?{'&'.join([f'{k}={v}' for k, v in params.items()])}"
    return redirect(auth_url)

@app.route('/oauth/callback')
def oauth_callback():
    """Handle OAuth callback and exchange code for token"""
    code = request.args.get('code')
    
    if not code:
        return jsonify({'success': False, 'message': 'Authorization failed'})
    
    try:
        token_data = {
            'client_id': OAUTH_CLIENT_ID,
            'client_secret': OAUTH_CLIENT_SECRET,
            'code': code,
            'redirect_uri': OAUTH_REDIRECT_URI,
            'grant_type': 'authorization_code'
        }
        
        token_response = requests.post(OAUTH_TOKEN_URL, data=token_data)
        token_json = token_response.json()
        
        if 'access_token' not in token_json:
            return jsonify({'success': False, 'message': 'Failed to get access token'})
        
        access_token = token_json['access_token']
        
        headers = {'Authorization': f'Bearer {access_token}'}
        user_response = requests.get(OAUTH_USER_INFO_URL, headers=headers)
        user_data = user_response.json()
        
        username = user_data.get('id', user_data.get('email', 'oauth_user'))
        email = user_data.get('email', '')
        
        # Check if user exists
        user = get_user_by_username(username)
        
        if not user:
            # Create new user
            user_id = create_user(username, email, oauth_provider='jamendo', oauth_token=access_token)
        else:
            user_id = user['id']
        
        session['username'] = username
        session['user_id'] = user_id
        session['oauth_token'] = access_token
        session['oauth_provider'] = 'jamendo'
        
        return redirect(url_for('dashboard'))
        
    except Exception as e:
        print(f"OAuth Error: {str(e)}")
        return jsonify({'success': False, 'message': f'OAuth error: {str(e)}'})

# ===================== Music API Integration =====================

def get_music_from_jamendo(emotion):
    """Get music from Jamendo API"""
    try:
        emotion_lower = emotion.lower()
        keywords = EMOTION_MUSIC_MAPPING.get(emotion_lower, EMOTION_MUSIC_MAPPING['neutral'])
        
        all_tracks = []
        
        for keyword in keywords[:3]:
            url = f"{JAMENDO_API_BASE}/tracks/"
            params = {
                'client_id': OAUTH_CLIENT_ID,
                'format': 'json',
                'limit': 20,
                'search': keyword,
                'include': 'musicinfo',
                'audioformat': 'mp31',
                'audiodlformat': 'mp32'
            }
            
            print(f"  → Searching Jamendo for: {keyword}")
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                
                for track in data.get('results', []):
                    audio_url = track.get('audio', '')
                    if not audio_url:
                        audio_url = track.get('audiodownload', '')
                    
                    if audio_url:
                        all_tracks.append({
                            'title': track.get('name', 'Unknown'),
                            'artist': track.get('artist_name', 'Unknown Artist'),
                            'url': audio_url,
                            'image': track.get('image', ''),
                            'duration': int(track.get('duration', 60)),
                            'source': 'Jamendo'
                        })
                
                if len(all_tracks) >= 10:
                    break
        
        if all_tracks:
            print(f"✅ Jamendo: Found {len(all_tracks)} tracks")
            return all_tracks[:10]
                
    except Exception as e:
        print(f"❌ Jamendo Error: {str(e)}")
    
    return None

def get_music_from_deezer(emotion):
    """Deezer API"""
    try:
        emotion_lower = emotion.lower()
        keywords = EMOTION_MUSIC_MAPPING.get(emotion_lower, EMOTION_MUSIC_MAPPING['neutral'])
        
        all_tracks = []
        
        for keyword in keywords[:3]:
            url = "https://api.deezer.com/search"
            params = {
                'q': keyword,
                'limit': 15
            }
            
            print(f"  → Searching Deezer for: {keyword}")
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                
                for track in data.get('data', []):
                    preview_url = track.get('preview')
                    if preview_url:
                        all_tracks.append({
                            'title': track.get('title', 'Unknown'),
                            'artist': track.get('artist', {}).get('name', 'Unknown Artist'),
                            'url': preview_url,
                            'image': track.get('album', {}).get('cover_medium', track.get('album', {}).get('cover_big', '')),
                            'duration': 30,
                            'source': 'Deezer'
                        })
                
                if len(all_tracks) >= 10:
                    break
        
        if all_tracks:
            seen = set()
            unique_tracks = []
            for track in all_tracks:
                track_key = f"{track['title']}_{track['artist']}"
                if track_key not in seen:
                    seen.add(track_key)
                    unique_tracks.append(track)
            
            print(f"✅ Deezer: Found {len(unique_tracks)} unique tracks")
            return unique_tracks[:10]
                
    except Exception as e:
        print(f"❌ Deezer Error: {str(e)}")
    
    return None

def get_music_from_itunes(emotion):
    """iTunes API"""
    try:
        emotion_lower = emotion.lower()
        keywords = EMOTION_MUSIC_MAPPING.get(emotion_lower, EMOTION_MUSIC_MAPPING['neutral'])
        
        all_tracks = []
        
        for keyword in keywords[:2]:
            url = "https://itunes.apple.com/search"
            params = {
                'term': keyword,
                'media': 'music',
                'entity': 'song',
                'limit': 15
            }
            
            print(f"  → Searching iTunes for: {keyword}")
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                
                for track in data.get('results', []):
                    preview_url = track.get('previewUrl')
                    if preview_url:
                        all_tracks.append({
                            'title': track.get('trackName', 'Unknown'),
                            'artist': track.get('artistName', 'Unknown Artist'),
                            'url': preview_url,
                            'image': track.get('artworkUrl100', '').replace('100x100', '300x300'),
                            'duration': 30,
                            'source': 'Apple Music'
                        })
                
                if len(all_tracks) >= 10:
                    break
        
        if all_tracks:
            print(f"✅ iTunes: Found {len(all_tracks)} tracks")
            return all_tracks[:10]
                
    except Exception as e:
        print(f"❌ iTunes Error: {str(e)}")
    
    return None

def get_fallback_tracks(emotion):
    """Fallback tracks"""
    fallback = {
        'happy': [
            {'title': 'Happy', 'artist': 'Pharrell Williams', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': 'https://e-cdns-images.dzcdn.net/images/cover/b298094ad1b1f9f6069c60f5770c3f9e/250x250-000000-80-0-0.jpg', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Good Life', 'artist': 'OneRepublic', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Walking on Sunshine', 'artist': 'Katrina and The Waves', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Best Day Of My Life', 'artist': 'American Authors', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Dancing Queen', 'artist': 'ABBA', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'sad': [
            {'title': 'Someone Like You', 'artist': 'Adele', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'The Scientist', 'artist': 'Coldplay', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Fix You', 'artist': 'Coldplay', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'All Too Well', 'artist': 'Taylor Swift', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'When I Was Your Man', 'artist': 'Bruno Mars', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'angry': [
            {'title': 'Break Stuff', 'artist': 'Limp Bizkit', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Enter Sandman', 'artist': 'Metallica', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Killing In The Name', 'artist': 'Rage Against The Machine', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'In The End', 'artist': 'Linkin Park', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Chop Suey', 'artist': 'System of a Down', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'fear': [
            {'title': 'Weightless', 'artist': 'Marconi Union', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Clair de Lune', 'artist': 'Claude Debussy', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Breathe Me', 'artist': 'Sia', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'The Sound of Silence', 'artist': 'Simon & Garfunkel', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Hallelujah', 'artist': 'Jeff Buckley', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'surprise': [
            {'title': 'Uptown Funk', 'artist': 'Mark Ronson ft. Bruno Mars', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Wake Me Up', 'artist': 'Avicii', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Counting Stars', 'artist': 'OneRepublic', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Titanium', 'artist': 'David Guetta ft. Sia', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Radioactive', 'artist': 'Imagine Dragons', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'disgust': [
            {'title': 'Lofi Hip Hop', 'artist': 'ChilledCow', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Sunday Morning', 'artist': 'Maroon 5', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'The Less I Know The Better', 'artist': 'Tame Impala', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Electric Feel', 'artist': 'MGMT', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Ho Hey', 'artist': 'The Lumineers', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ],
        'neutral': [
            {'title': 'Lofi Study Beats', 'artist': 'Study Music', 'url': 'https://cdns-preview-e.dzcdn.net/stream/c-e77d23e0c8ed7567a507a6d1b6a9ca1b-8.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Coffee Shop Ambience', 'artist': 'Instrumental', 'url': 'https://cdns-preview-d.dzcdn.net/stream/c-d5e9b2a6c8ed7567a507a6d1b6a9ca1b-7.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Ambient Focus', 'artist': 'Background Music', 'url': 'https://cdns-preview-a.dzcdn.net/stream/c-a3f8c9d7e8ed7567a507a6d1b6a9ca1b-6.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Deep Work', 'artist': 'Productivity Sounds', 'url': 'https://cdns-preview-b.dzcdn.net/stream/c-b2e7d8c6e8ed7567a507a6d1b6a9ca1b-5.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
            {'title': 'Calm Piano', 'artist': 'Relaxing Music', 'url': 'https://cdns-preview-c.dzcdn.net/stream/c-c1d6e9b5e8ed7567a507a6d1b6a9ca1b-4.mp3', 'image': '', 'duration': 30, 'source': 'Fallback'},
        ]
    }
    
    tracks = fallback.get(emotion.lower(), fallback['neutral'])
    print(f"ℹ️  Using fallback tracks for emotion '{emotion}'")
    return tracks

# ===================== Main Routes =====================

@app.route('/')
def index():
    return render_template('landing.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        data = request.json
        username = data.get('username')
        email = data.get('email')
        password = data.get('password')
        
        # Check if user already exists
        existing_user = get_user_by_username(username)
        if existing_user:
            return jsonify({'success': False, 'message': 'Username already exists'})
        
        try:
            # Create new user
            user_id = create_user(username, email, password=password)
            return jsonify({'success': True, 'message': 'Registration successful'})
        except Exception as e:
            return jsonify({'success': False, 'message': f'Registration failed: {str(e)}'})
    
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        data = request.json
        username = data.get('username')
        password = data.get('password')
        
        user = get_user_by_username(username)
        
        if not user:
            return jsonify({'success': False, 'message': 'User not found'})
        
        if user['password'] and check_password_hash(user['password'], password):
            session['username'] = username
            session['user_id'] = user['id']
            return jsonify({'success': True, 'message': 'Login successful'})
        
        return jsonify({'success': False, 'message': 'Invalid credentials'})
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('dashboard.html')

@app.route('/history')
def history():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('history.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/detect_emotion', methods=['POST'])
def detect_emotion():
    try:
        data = request.json
        image_data = data.get('image')
        
        # Decode base64 image
        image_data = image_data.split(',')[1]
        image_bytes = base64.b64decode(image_data)
        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        
        if img is None:
            raise Exception("Failed to decode image")
        
        print("🔍 Analyzing emotion...")
        
        # Detect emotion using DeepFace
        result = DeepFace.analyze(img, actions=['emotion'], enforce_detection=False)
        
        if isinstance(result, list):
            result = result[0]
        
        dominant_emotion = result['dominant_emotion']
        emotion_scores = result['emotion']
        
        # Convert NumPy float32 to Python float for JSON serialization
        emotion_scores_serializable = {k: float(v) for k, v in emotion_scores.items()}
        
        print(f"✅ Detected emotion: {dominant_emotion}")
        
        # Check if same emotion as last time for this user
        should_shuffle = False
        last_emotion = None
        
        if 'user_id' in session:
            user_id = session['user_id']
            last_emotion = get_last_emotion(user_id)
            
            # If same emotion detected, we'll shuffle the songs
            if last_emotion and last_emotion == dominant_emotion:
                should_shuffle = True
                print(f"🔀 Same emotion '{dominant_emotion}' detected - will shuffle songs")
            
            # Save to database (use the serializable version)
            save_emotion_history(user_id, dominant_emotion, emotion_scores_serializable)
        
        # Get music recommendations
        music_tracks = get_music_for_emotion(dominant_emotion, shuffle=should_shuffle)
        
        return jsonify({
            'success': True,
            'emotion': dominant_emotion,
            'scores': emotion_scores_serializable,
            'music': music_tracks,
            'shuffled': should_shuffle
        })
        
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({
            'success': False,
            'message': str(e),
            'music': get_fallback_tracks('neutral')
        })
def get_music_for_emotion(emotion, shuffle=False):
    """Get music recommendations"""
    print(f"🎵 Fetching music for emotion: {emotion}")
    
    if shuffle:
        print("🔀 Shuffling songs for repeated emotion")
    
    # Try Deezer first (most reliable for previews)
    tracks = get_music_from_deezer(emotion)
    if tracks and len(tracks) >= 5:
        if shuffle:
            random.shuffle(tracks)
        print(f"✅ Using {len(tracks)} tracks from Deezer{' (shuffled)' if shuffle else ''}")
        return tracks
    
    # Try iTunes as backup
    itunes_tracks = get_music_from_itunes(emotion)
    if itunes_tracks:
        if not tracks:
            tracks = itunes_tracks
        else:
            tracks.extend(itunes_tracks)
        
        if len(tracks) >= 5:
            if shuffle:
                random.shuffle(tracks)
            print(f"✅ Using {len(tracks)} combined tracks{' (shuffled)' if shuffle else ''}")
            return tracks[:10]
    
    # Try Jamendo
    jamendo_tracks = get_music_from_jamendo(emotion)
    if jamendo_tracks:
        if not tracks:
            tracks = jamendo_tracks
        else:
            tracks.extend(jamendo_tracks)
    
    if tracks and len(tracks) >= 3:
        if shuffle:
            random.shuffle(tracks)
        print(f"✅ Using {len(tracks)} tracks from multiple sources{' (shuffled)' if shuffle else ''}")
        return tracks[:10]
    
    # Final fallback
    print("⚠️ All APIs failed, using fallback tracks")
    fallback = get_fallback_tracks(emotion)
    if shuffle:
        random.shuffle(fallback)
        print("🔀 Shuffled fallback tracks")
    return fallback

@app.route('/get_history', methods=['GET'])
def get_history():
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not logged in'})
    
    user_id = session['user_id']
    history = get_user_emotion_history(user_id, limit=50)
    
    return jsonify({
        'success': True,
        'history': history
    })

@app.route('/get_analytics', methods=['GET'])
def get_analytics():
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not logged in'})
    
    user_id = session['user_id']
    analytics = get_emotion_analytics(user_id)
    
    return jsonify({
        'success': True,
        **analytics
    })

@app.route('/track_music_play', methods=['POST'])
def track_music_play():
    """Track when a user plays a music track"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not logged in'})
    
    try:
        data = request.json
        user_id = session['user_id']
        emotion = data.get('emotion')
        track_title = data.get('track_title')
        track_artist = data.get('track_artist')
        track_source = data.get('track_source')
        
        save_music_play(user_id, emotion, track_title, track_artist, track_source)
        
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@app.route('/get_user_stats', methods=['GET'])
def get_user_stats():
    """Get comprehensive user statistics"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Not logged in'})
    
    user_id = session['user_id']
    
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Get user info
        user = get_user_by_id(user_id)
        
        # Get emotion stats
        analytics = get_emotion_analytics(user_id)
        
        # Get most played tracks
        cursor.execute('''
            SELECT track_title, track_artist, COUNT(*) as play_count
            FROM music_history
            WHERE user_id = ?
            GROUP BY track_title, track_artist
            ORDER BY play_count DESC
            LIMIT 10
        ''', (user_id,))
        
        top_tracks = []
        for row in cursor.fetchall():
            top_tracks.append({
                'title': row['track_title'],
                'artist': row['track_artist'],
                'plays': row['play_count']
            })
        
        # Get activity timeline (last 7 days)
        cursor.execute('''
            SELECT DATE(timestamp) as date, COUNT(*) as sessions
            FROM emotion_history
            WHERE user_id = ? AND timestamp >= DATE('now', '-7 days')
            GROUP BY DATE(timestamp)
            ORDER BY date DESC
        ''', (user_id,))
        
        activity_timeline = []
        for row in cursor.fetchall():
            activity_timeline.append({
                'date': row['date'],
                'sessions': row['sessions']
            })
        
        return jsonify({
            'success': True,
            'username': user['username'],
            'member_since': user['created_at'],
            'analytics': analytics,
            'top_tracks': top_tracks,
            'activity_timeline': activity_timeline
        })

if __name__ == '__main__':
    print("="*60)
    print("🎵 SoulSync - AI Music Therapy Platform")
    print("="*60)
    
    # Initialize database
    init_db()
    
    # Download models on startup
    download_models()
    
    print("✅ SQLite Database: ACTIVE")
    print("✅ Deezer API: ACTIVE (Primary - Most Reliable)")
    print("✅ iTunes API: ACTIVE (Secondary)")
    print("✅ Jamendo API: ACTIVE (Tertiary)")
    print("✅ High-quality fallback tracks ready")
    print("✅ Server starting on: http://localhost:5000")
    print("="*60)
    app.run(debug=True, host='0.0.0.0', port=5000)