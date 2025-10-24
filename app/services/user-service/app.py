from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
import os
import datetime
import redis
import json

app = Flask(__name__)
CORS(app)

# Configuration
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/user_db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Redis connection
redis_host = os.getenv('REDIS_HOST', 'localhost')
redis_port = int(os.getenv('REDIS_PORT', 6379))
redis_client = redis.Redis(host=redis_host, port=redis_port, decode_responses=True)

# Models
class UserProfile(db.Model):
    __tablename__ = 'user_profiles'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, unique=True, nullable=False)
    username = db.Column(db.String(80), nullable=False)
    bio = db.Column(db.Text)
    favorite_ciphers = db.Column(db.JSON)
    reading_history = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

class UserPreferences(db.Model):
    __tablename__ = 'user_preferences'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user_profiles.user_id'), nullable=False)
    theme = db.Column(db.String(20), default='dark')
    notifications_enabled = db.Column(db.Boolean, default=True)
    language = db.Column(db.String(10), default='en')

# Initialize database
from sqlalchemy.exc import IntegrityError
with app.app_context():
    try:
        db.create_all()
    except IntegrityError:
        # Ignore duplicate-object errors during concurrent create_all in dev
        pass

# Routes
@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'healthy', 'service': 'user-service'}), 200

@app.route('/profile', methods=['POST'])
def create_profile():
    data = request.get_json()
    
    if not data or not data.get('user_id') or not data.get('username'):
        return jsonify({'error': 'user_id and username are required'}), 400
    
    # Check if profile exists
    existing_profile = UserProfile.query.filter_by(user_id=data['user_id']).first()
    if existing_profile:
        return jsonify({'error': 'Profile already exists'}), 400
    
    profile = UserProfile(
        user_id=data['user_id'],
        username=data['username'],
        bio=data.get('bio', ''),
        favorite_ciphers=[],
        reading_history=[]
    )
    
    preferences = UserPreferences(
        user_id=data['user_id']
    )
    
    db.session.add(profile)
    db.session.add(preferences)
    db.session.commit()
    
    # Cache in Redis
    cache_key = f"profile:{data['user_id']}"
    redis_client.setex(cache_key, 3600, json.dumps({
        'user_id': profile.user_id,
        'username': profile.username,
        'bio': profile.bio
    }))
    
    return jsonify({
        'message': 'Profile created',
        'profile': {
            'user_id': profile.user_id,
            'username': profile.username,
            'bio': profile.bio
        }
    }), 201

@app.route('/profile/<int:user_id>', methods=['GET'])
def get_profile(user_id):
    # Try cache first
    cache_key = f"profile:{user_id}"
    cached = redis_client.get(cache_key)
    
    if cached:
        return jsonify({'profile': json.loads(cached), 'source': 'cache'}), 200
    
    profile = UserProfile.query.filter_by(user_id=user_id).first()
    
    if not profile:
        return jsonify({'error': 'Profile not found'}), 404
    
    profile_data = {
        'user_id': profile.user_id,
        'username': profile.username,
        'bio': profile.bio,
        'favorite_ciphers': profile.favorite_ciphers or [],
        'reading_history': profile.reading_history or []
    }
    
    # Cache it
    redis_client.setex(cache_key, 3600, json.dumps(profile_data))
    
    return jsonify({'profile': profile_data, 'source': 'database'}), 200

@app.route('/profile/<int:user_id>', methods=['PUT'])
def update_profile(user_id):
    data = request.get_json()
    profile = UserProfile.query.filter_by(user_id=user_id).first()
    
    if not profile:
        return jsonify({'error': 'Profile not found'}), 404
    
    if 'bio' in data:
        profile.bio = data['bio']
    if 'favorite_ciphers' in data:
        profile.favorite_ciphers = data['favorite_ciphers']
    
    profile.updated_at = datetime.datetime.utcnow()
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"profile:{user_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Profile updated'}), 200

@app.route('/profile/<int:user_id>/reading-history', methods=['POST'])
def add_reading_history(user_id):
    data = request.get_json()
    profile = UserProfile.query.filter_by(user_id=user_id).first()
    
    if not profile:
        return jsonify({'error': 'Profile not found'}), 404
    
    history = profile.reading_history or []
    history.append({
        'narrative_id': data.get('narrative_id'),
        'timestamp': datetime.datetime.utcnow().isoformat()
    })
    
    profile.reading_history = history[-50:]  # Keep last 50
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"profile:{user_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Reading history updated'}), 200

@app.route('/preferences/<int:user_id>', methods=['GET'])
def get_preferences(user_id):
    prefs = UserPreferences.query.filter_by(user_id=user_id).first()
    
    if not prefs:
        return jsonify({'error': 'Preferences not found'}), 404
    
    return jsonify({
        'theme': prefs.theme,
        'notifications_enabled': prefs.notifications_enabled,
        'language': prefs.language
    }), 200

@app.route('/preferences/<int:user_id>', methods=['PUT'])
def update_preferences(user_id):
    data = request.get_json()
    prefs = UserPreferences.query.filter_by(user_id=user_id).first()
    
    if not prefs:
        return jsonify({'error': 'Preferences not found'}), 404
    
    if 'theme' in data:
        prefs.theme = data['theme']
    if 'notifications_enabled' in data:
        prefs.notifications_enabled = data['notifications_enabled']
    if 'language' in data:
        prefs.language = data['language']
    
    db.session.commit()
    
    return jsonify({'message': 'Preferences updated'}), 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5002, debug=True)
