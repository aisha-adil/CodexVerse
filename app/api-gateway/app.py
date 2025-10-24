from flask import Flask, request, jsonify
from flask_cors import CORS
import requests
import os
import jwt
from functools import wraps

app = Flask(__name__)
CORS(app)

# Configuration
SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')

# Service URLs
SERVICES = {
    'auth': os.getenv('AUTH_SERVICE_URL', 'http://localhost:5001'),
    'user': os.getenv('USER_SERVICE_URL', 'http://localhost:5002'),
    'cipher': os.getenv('CIPHER_SERVICE_URL', 'http://localhost:5003'),
    'narrative': os.getenv('NARRATIVE_SERVICE_URL', 'http://localhost:5004')
}

# Auth middleware
def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        
        if 'Authorization' in request.headers:
            auth_header = request.headers['Authorization']
            try:
                token = auth_header.split(' ')[1]  # Bearer <token>
            except IndexError:
                return jsonify({'error': 'Invalid token format'}), 401
        
        if not token:
            return jsonify({'error': 'Token is missing'}), 401
        
        try:
            # Verify token with auth service
            response = requests.post(
                f"{SERVICES['auth']}/verify-token",
                json={'token': token},
                timeout=5
            )
            
            if response.status_code != 200:
                return jsonify({'error': 'Invalid or expired token'}), 401
            
            # Attach user info to request
            request.user_data = response.json()
            
        except Exception as e:
            return jsonify({'error': 'Token verification failed'}), 401
        
        return f(*args, **kwargs)
    
    return decorated

# Health check
@app.route('/health', methods=['GET'])
def health():
    services_health = {}
    
    for service_name, service_url in SERVICES.items():
        try:
            response = requests.get(f"{service_url}/health", timeout=2)
            services_health[service_name] = {
                'status': 'healthy' if response.status_code == 200 else 'unhealthy',
                'url': service_url
            }
        except Exception as e:
            services_health[service_name] = {
                'status': 'unreachable',
                'url': service_url,
                'error': str(e)
            }
    
    all_healthy = all(s['status'] == 'healthy' for s in services_health.values())
    
    return jsonify({
        'gateway': 'healthy',
        'services': services_health
    }), 200 if all_healthy else 503

# Auth Service Routes
@app.route('/api/auth/signup', methods=['POST'])
def signup():
    try:
        response = requests.post(
            f"{SERVICES['auth']}/signup",
            json=request.get_json(),
            timeout=10
        )
        
        # If signup successful, create user profile
        if response.status_code == 201:
            user_data = response.json()
            try:
                requests.post(
                    f"{SERVICES['user']}/profile",
                    json={
                        'user_id': user_data['user']['id'],
                        'username': user_data['user']['username']
                    },
                    timeout=5
                )
            except Exception as e:
                print(f"Failed to create user profile: {e}")
        
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Auth service unavailable', 'details': str(e)}), 503

@app.route('/api/auth/login', methods=['POST'])
def login():
    try:
        response = requests.post(
            f"{SERVICES['auth']}/login",
            json=request.get_json(),
            timeout=10
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Auth service unavailable', 'details': str(e)}), 503

@app.route('/api/auth/forgot-password', methods=['POST'])
def forgot_password():
    try:
        response = requests.post(
            f"{SERVICES['auth']}/forgot-password",
            json=request.get_json(),
            timeout=10
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Auth service unavailable', 'details': str(e)}), 503

@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    try:
        response = requests.post(
            f"{SERVICES['auth']}/reset-password",
            json=request.get_json(),
            timeout=10
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Auth service unavailable', 'details': str(e)}), 503

# User Service Routes
@app.route('/api/users/profile/<int:user_id>', methods=['GET'])
@token_required
def get_user_profile(user_id):
    try:
        response = requests.get(
            f"{SERVICES['user']}/profile/{user_id}",
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'User service unavailable', 'details': str(e)}), 503

@app.route('/api/users/profile/<int:user_id>', methods=['PUT'])
@token_required
def update_user_profile(user_id):
    try:
        response = requests.put(
            f"{SERVICES['user']}/profile/{user_id}",
            json=request.get_json(),
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'User service unavailable', 'details': str(e)}), 503

@app.route('/api/users/preferences/<int:user_id>', methods=['GET', 'PUT'])
@token_required
def user_preferences(user_id):
    try:
        if request.method == 'GET':
            response = requests.get(
                f"{SERVICES['user']}/preferences/{user_id}",
                timeout=5
            )
        else:
            response = requests.put(
                f"{SERVICES['user']}/preferences/{user_id}",
                json=request.get_json(),
                timeout=5
            )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'User service unavailable', 'details': str(e)}), 503

# Cipher Service Routes
@app.route('/api/cipher/list', methods=['GET'])
def list_ciphers():
    try:
        response = requests.get(
            f"{SERVICES['cipher']}/ciphers",
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Cipher service unavailable', 'details': str(e)}), 503

@app.route('/api/cipher/encode', methods=['POST'])
@token_required
def encode_text():
    try:
        data = request.get_json()
        data['user_id'] = request.user_data.get('user_id', 0)
        
        response = requests.post(
            f"{SERVICES['cipher']}/encode",
            json=data,
            timeout=10
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Cipher service unavailable', 'details': str(e)}), 503

@app.route('/api/cipher/decode', methods=['POST'])
@token_required
def decode_text():
    try:
        data = request.get_json()
        data['user_id'] = request.user_data.get('user_id', 0)
        
        response = requests.post(
            f"{SERVICES['cipher']}/decode",
            json=data,
            timeout=10
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Cipher service unavailable', 'details': str(e)}), 503

@app.route('/api/cipher/history/<int:user_id>', methods=['GET'])
@token_required
def cipher_history(user_id):
    try:
        response = requests.get(
            f"{SERVICES['cipher']}/history/{user_id}",
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Cipher service unavailable', 'details': str(e)}), 503

@app.route('/api/cipher/stats', methods=['GET'])
def cipher_stats():
    try:
        response = requests.get(
            f"{SERVICES['cipher']}/stats",
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Cipher service unavailable', 'details': str(e)}), 503

# Narrative Service Routes
@app.route('/api/narratives', methods=['GET', 'POST'])
def narratives():
    try:
        if request.method == 'GET':
            params = request.args.to_dict()
            response = requests.get(
                f"{SERVICES['narrative']}/narratives",
                params=params,
                timeout=5
            )
        else:
            # POST requires authentication
            auth_header = request.headers.get('Authorization')
            if not auth_header:
                return jsonify({'error': 'Authentication required'}), 401
            
            response = requests.post(
                f"{SERVICES['narrative']}/narratives",
                json=request.get_json(),
                timeout=10
            )
        
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Narrative service unavailable', 'details': str(e)}), 503

@app.route('/api/narratives/<int:narrative_id>', methods=['GET', 'PUT', 'DELETE'])
def narrative_detail(narrative_id):
    try:
        if request.method == 'GET':
            response = requests.get(
                f"{SERVICES['narrative']}/narratives/{narrative_id}",
                timeout=5
            )
        elif request.method == 'PUT':
            response = requests.put(
                f"{SERVICES['narrative']}/narratives/{narrative_id}",
                json=request.get_json(),
                timeout=5
            )
        else:  # DELETE
            response = requests.delete(
                f"{SERVICES['narrative']}/narratives/{narrative_id}",
                json=request.get_json(),
                timeout=5
            )
        
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Narrative service unavailable', 'details': str(e)}), 503

@app.route('/api/narratives/<int:narrative_id>/like', methods=['POST'])
@token_required
def like_narrative(narrative_id):
    try:
        data = request.get_json() or {}
        data['user_id'] = request.user_data.get('user_id')
        
        response = requests.post(
            f"{SERVICES['narrative']}/narratives/{narrative_id}/like",
            json=data,
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Narrative service unavailable', 'details': str(e)}), 503

@app.route('/api/narratives/<int:narrative_id>/unlike', methods=['POST'])
@token_required
def unlike_narrative(narrative_id):
    try:
        data = request.get_json() or {}
        data['user_id'] = request.user_data.get('user_id')
        
        response = requests.post(
            f"{SERVICES['narrative']}/narratives/{narrative_id}/unlike",
            json=data,
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Narrative service unavailable', 'details': str(e)}), 503

@app.route('/api/narratives/stats', methods=['GET'])
def narrative_stats():
    try:
        response = requests.get(
            f"{SERVICES['narrative']}/stats",
            timeout=5
        )
        return jsonify(response.json()), response.status_code
    except Exception as e:
        return jsonify({'error': 'Narrative service unavailable', 'details': str(e)}), 503

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
