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
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/narrative_db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Redis connection
redis_host = os.getenv('REDIS_HOST', 'localhost')
redis_port = int(os.getenv('REDIS_PORT', 6379))
redis_client = redis.Redis(host=redis_host, port=redis_port, decode_responses=True)

# Models
class Narrative(db.Model):
    __tablename__ = 'narratives'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    cipher_type = db.Column(db.String(50))
    is_encrypted = db.Column(db.Boolean, default=False)
    category = db.Column(db.String(50))  # story, poem, riddle
    tags = db.Column(db.JSON)
    views = db.Column(db.Integer, default=0)
    likes = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

class NarrativeLike(db.Model):
    __tablename__ = 'narrative_likes'
    id = db.Column(db.Integer, primary_key=True)
    narrative_id = db.Column(db.Integer, db.ForeignKey('narratives.id'), nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    
    __table_args__ = (db.UniqueConstraint('narrative_id', 'user_id', name='unique_like'),)

# Initialize database
from sqlalchemy.exc import IntegrityError
with app.app_context():
    try:
        db.create_all()
    except IntegrityError:
        # Another process may have created objects concurrently — ignore in dev
        pass

# Routes
@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'healthy', 'service': 'narrative-service'}), 200

@app.route('/narratives', methods=['POST'])
def create_narrative():
    data = request.get_json()
    
    if not data or not data.get('user_id') or not data.get('title') or not data.get('content'):
        return jsonify({'error': 'user_id, title, and content are required'}), 400
    
    narrative = Narrative(
        user_id=data['user_id'],
        title=data['title'],
        content=data['content'],
        cipher_type=data.get('cipher_type'),
        is_encrypted=data.get('is_encrypted', False),
        category=data.get('category', 'story'),
        tags=data.get('tags', [])
    )
    
    db.session.add(narrative)
    db.session.commit()
    
    return jsonify({
        'message': 'Narrative created',
        'narrative': {
            'id': narrative.id,
            'title': narrative.title,
            'category': narrative.category,
            'is_encrypted': narrative.is_encrypted,
            'created_at': narrative.created_at.isoformat()
        }
    }), 201

@app.route('/narratives', methods=['GET'])
def list_narratives():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    category = request.args.get('category')
    user_id = request.args.get('user_id', type=int)
    
    query = Narrative.query
    
    if category:
        query = query.filter_by(category=category)
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    narratives = query.order_by(Narrative.created_at.desc())\
        .paginate(page=page, per_page=per_page, error_out=False)
    
    result = [{
        'id': n.id,
        'user_id': n.user_id,
        'title': n.title,
        'content': n.content[:200] + '...' if len(n.content) > 200 else n.content,
        'cipher_type': n.cipher_type,
        'is_encrypted': n.is_encrypted,
        'category': n.category,
        'tags': n.tags,
        'views': n.views,
        'likes': n.likes,
        'created_at': n.created_at.isoformat()
    } for n in narratives.items]
    
    return jsonify({
        'narratives': result,
        'total': narratives.total,
        'page': page,
        'per_page': per_page,
        'pages': narratives.pages
    }), 200

@app.route('/narratives/<int:narrative_id>', methods=['GET'])
def get_narrative(narrative_id):
    # Try cache first
    cache_key = f"narrative:{narrative_id}"
    cached = redis_client.get(cache_key)
    
    if cached:
        narrative_data = json.loads(cached)
        # Increment view count
        narrative = Narrative.query.get(narrative_id)
        if narrative:
            narrative.views += 1
            db.session.commit()
        return jsonify({'narrative': narrative_data, 'source': 'cache'}), 200
    
    narrative = Narrative.query.get(narrative_id)
    
    if not narrative:
        return jsonify({'error': 'Narrative not found'}), 404
    
    # Increment view count
    narrative.views += 1
    db.session.commit()
    
    narrative_data = {
        'id': narrative.id,
        'user_id': narrative.user_id,
        'title': narrative.title,
        'content': narrative.content,
        'cipher_type': narrative.cipher_type,
        'is_encrypted': narrative.is_encrypted,
        'category': narrative.category,
        'tags': narrative.tags,
        'views': narrative.views,
        'likes': narrative.likes,
        'created_at': narrative.created_at.isoformat()
    }
    
    # Cache for 10 minutes
    redis_client.setex(cache_key, 600, json.dumps(narrative_data))
    
    return jsonify({'narrative': narrative_data, 'source': 'database'}), 200

@app.route('/narratives/<int:narrative_id>', methods=['PUT'])
def update_narrative(narrative_id):
    data = request.get_json()
    narrative = Narrative.query.get(narrative_id)
    
    if not narrative:
        return jsonify({'error': 'Narrative not found'}), 404
    
    # Check ownership
    if data.get('user_id') != narrative.user_id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if 'title' in data:
        narrative.title = data['title']
    if 'content' in data:
        narrative.content = data['content']
    if 'tags' in data:
        narrative.tags = data['tags']
    
    narrative.updated_at = datetime.datetime.utcnow()
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"narrative:{narrative_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Narrative updated'}), 200

@app.route('/narratives/<int:narrative_id>', methods=['DELETE'])
def delete_narrative(narrative_id):
    data = request.get_json()
    narrative = Narrative.query.get(narrative_id)
    
    if not narrative:
        return jsonify({'error': 'Narrative not found'}), 404
    
    # Check ownership
    if data.get('user_id') != narrative.user_id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    db.session.delete(narrative)
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"narrative:{narrative_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Narrative deleted'}), 200

@app.route('/narratives/<int:narrative_id>/like', methods=['POST'])
def like_narrative(narrative_id):
    data = request.get_json()
    user_id = data.get('user_id')
    
    if not user_id:
        return jsonify({'error': 'user_id is required'}), 400
    
    narrative = Narrative.query.get(narrative_id)
    if not narrative:
        return jsonify({'error': 'Narrative not found'}), 404
    
    # Check if already liked
    existing_like = NarrativeLike.query.filter_by(
        narrative_id=narrative_id,
        user_id=user_id
    ).first()
    
    if existing_like:
        return jsonify({'message': 'Already liked'}), 200
    
    like = NarrativeLike(narrative_id=narrative_id, user_id=user_id)
    narrative.likes += 1
    
    db.session.add(like)
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"narrative:{narrative_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Narrative liked', 'total_likes': narrative.likes}), 200

@app.route('/narratives/<int:narrative_id>/unlike', methods=['POST'])
def unlike_narrative(narrative_id):
    data = request.get_json()
    user_id = data.get('user_id')
    
    if not user_id:
        return jsonify({'error': 'user_id is required'}), 400
    
    like = NarrativeLike.query.filter_by(
        narrative_id=narrative_id,
        user_id=user_id
    ).first()
    
    if not like:
        return jsonify({'message': 'Not liked yet'}), 200
    
    narrative = Narrative.query.get(narrative_id)
    if narrative:
        narrative.likes = max(0, narrative.likes - 1)
    
    db.session.delete(like)
    db.session.commit()
    
    # Invalidate cache
    cache_key = f"narrative:{narrative_id}"
    redis_client.delete(cache_key)
    
    return jsonify({'message': 'Narrative unliked', 'total_likes': narrative.likes}), 200

@app.route('/stats', methods=['GET'])
def get_stats():
    total_narratives = db.session.query(Narrative).count()
    category_counts = db.session.query(
        Narrative.category,
        db.func.count(Narrative.id)
    ).group_by(Narrative.category).all()
    
    return jsonify({
        'total_narratives': total_narratives,
        'by_category': {cat: count for cat, count in category_counts}
    }), 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5004, debug=True)
