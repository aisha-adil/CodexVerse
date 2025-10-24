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
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/cipher_db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Redis connection
redis_host = os.getenv('REDIS_HOST', 'localhost')
redis_port = int(os.getenv('REDIS_PORT', 6379))
redis_client = redis.Redis(host=redis_host, port=redis_port, decode_responses=True)

# Models
class CipherHistory(db.Model):
    __tablename__ = 'cipher_history'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    cipher_type = db.Column(db.String(50), nullable=False)
    input_text = db.Column(db.Text, nullable=False)
    output_text = db.Column(db.Text, nullable=False)
    operation = db.Column(db.String(20), nullable=False)  # encode or decode
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

# Initialize database
from sqlalchemy.exc import IntegrityError
with app.app_context():
    try:
        db.create_all()
    except IntegrityError:
        # Another process may have created objects concurrently — ignore in dev
        pass

# Cipher Algorithms
class CipherEngine:
    @staticmethod
    def caesar_cipher(text, shift, decode=False):
        if decode:
            shift = -shift
        result = []
        for char in text:
            if char.isalpha():
                ascii_offset = 65 if char.isupper() else 97
                shifted = (ord(char) - ascii_offset + shift) % 26 + ascii_offset
                result.append(chr(shifted))
            else:
                result.append(char)
        return ''.join(result)
    
    @staticmethod
    def rot13(text):
        return CipherEngine.caesar_cipher(text, 13)
    
    @staticmethod
    def vigenere_cipher(text, key, decode=False):
        result = []
        key = key.upper()
        key_index = 0
        
        for char in text:
            if char.isalpha():
                ascii_offset = 65 if char.isupper() else 97
                key_char = key[key_index % len(key)]
                shift = ord(key_char) - 65
                
                if decode:
                    shift = -shift
                
                shifted = (ord(char) - ascii_offset + shift) % 26 + ascii_offset
                result.append(chr(shifted))
                key_index += 1
            else:
                result.append(char)
        
        return ''.join(result)
    
    @staticmethod
    def atbash_cipher(text):
        result = []
        for char in text:
            if char.isalpha():
                if char.isupper():
                    result.append(chr(90 - (ord(char) - 65)))
                else:
                    result.append(chr(122 - (ord(char) - 97)))
            else:
                result.append(char)
        return ''.join(result)

# Routes
@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'healthy', 'service': 'cipher-service'}), 200

@app.route('/ciphers', methods=['GET'])
def list_ciphers():
    ciphers = [
        {'name': 'caesar', 'description': 'Caesar cipher with customizable shift', 'requires_key': True},
        {'name': 'rot13', 'description': 'ROT13 cipher (Caesar with shift 13)', 'requires_key': False},
        {'name': 'vigenere', 'description': 'Vigenère cipher with keyword', 'requires_key': True},
        {'name': 'atbash', 'description': 'Atbash cipher (reverse alphabet)', 'requires_key': False}
    ]
    return jsonify({'ciphers': ciphers}), 200

@app.route('/encode', methods=['POST'])
def encode():
    data = request.get_json()
    
    if not data or not data.get('text') or not data.get('cipher_type'):
        return jsonify({'error': 'text and cipher_type are required'}), 400
    
    text = data['text']
    cipher_type = data['cipher_type'].lower()
    user_id = data.get('user_id', 0)
    
    try:
        if cipher_type == 'caesar':
            shift = int(data.get('key', 3))
            result = CipherEngine.caesar_cipher(text, shift)
        elif cipher_type == 'rot13':
            result = CipherEngine.rot13(text)
        elif cipher_type == 'vigenere':
            key = data.get('key', 'KEY')
            result = CipherEngine.vigenere_cipher(text, key)
        elif cipher_type == 'atbash':
            result = CipherEngine.atbash_cipher(text)
        else:
            return jsonify({'error': 'Unknown cipher type'}), 400
        
        # Save to history
        history = CipherHistory(
            user_id=user_id,
            cipher_type=cipher_type,
            input_text=text,
            output_text=result,
            operation='encode'
        )
        db.session.add(history)
        db.session.commit()
        
        return jsonify({
            'encoded_text': result,
            'cipher_type': cipher_type,
            'history_id': history.id
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/decode', methods=['POST'])
def decode():
    data = request.get_json()
    
    if not data or not data.get('text') or not data.get('cipher_type'):
        return jsonify({'error': 'text and cipher_type are required'}), 400
    
    text = data['text']
    cipher_type = data['cipher_type'].lower()
    user_id = data.get('user_id', 0)
    
    try:
        if cipher_type == 'caesar':
            shift = int(data.get('key', 3))
            result = CipherEngine.caesar_cipher(text, shift, decode=True)
        elif cipher_type == 'rot13':
            result = CipherEngine.rot13(text)  # ROT13 is symmetric
        elif cipher_type == 'vigenere':
            key = data.get('key', 'KEY')
            result = CipherEngine.vigenere_cipher(text, key, decode=True)
        elif cipher_type == 'atbash':
            result = CipherEngine.atbash_cipher(text)  # Atbash is symmetric
        else:
            return jsonify({'error': 'Unknown cipher type'}), 400
        
        # Save to history
        history = CipherHistory(
            user_id=user_id,
            cipher_type=cipher_type,
            input_text=text,
            output_text=result,
            operation='decode'
        )
        db.session.add(history)
        db.session.commit()
        
        return jsonify({
            'decoded_text': result,
            'cipher_type': cipher_type,
            'history_id': history.id
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/history/<int:user_id>', methods=['GET'])
def get_history(user_id):
    limit = request.args.get('limit', 20, type=int)
    
    history = CipherHistory.query.filter_by(user_id=user_id)\
        .order_by(CipherHistory.created_at.desc())\
        .limit(limit)\
        .all()
    
    result = [{
        'id': h.id,
        'cipher_type': h.cipher_type,
        'operation': h.operation,
        'input_text': h.input_text[:100],  # Truncate for preview
        'output_text': h.output_text[:100],
        'created_at': h.created_at.isoformat()
    } for h in history]
    
    return jsonify({'history': result}), 200

@app.route('/stats', methods=['GET'])
def get_stats():
    # Cache stats for 5 minutes
    cache_key = 'cipher_stats'
    cached = redis_client.get(cache_key)
    
    if cached:
        return jsonify({'stats': json.loads(cached), 'source': 'cache'}), 200
    
    total_operations = db.session.query(CipherHistory).count()
    cipher_counts = db.session.query(
        CipherHistory.cipher_type,
        db.func.count(CipherHistory.id)
    ).group_by(CipherHistory.cipher_type).all()
    
    stats = {
        'total_operations': total_operations,
        'cipher_usage': {cipher: count for cipher, count in cipher_counts}
    }
    
    redis_client.setex(cache_key, 300, json.dumps(stats))
    
    return jsonify({'stats': stats, 'source': 'database'}), 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5003, debug=True)
