from flask import Flask, request, jsonify
from flask_cors import CORS
import cv2
import numpy as np
import os
from werkzeug.utils import secure_filename
import base64
from io import BytesIO
from PIL import Image
import logging

app = Flask(__name__)
CORS(app)  # Enable CORS for frontend communication

# Configuration
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp'}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max file size

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH

# Create upload directory if it doesn't exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def decode_base64_image(base64_string):
    """Convert base64 string to OpenCV image"""
    try:
        # Remove data:image/jpeg;base64, prefix if present
        if ',' in base64_string:
            base64_string = base64_string.split(',')[1]
        
        # Decode base64
        image_data = base64.b64decode(base64_string)
        
        # Convert to PIL Image
        pil_image = Image.open(BytesIO(image_data))
        
        # Convert to OpenCV format
        cv_image = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
        
        return cv_image
    except Exception as e:
        logger.error(f"Error decoding base64 image: {e}")
        return None

def analyze_dirtiness(images):
    """
    Analyze car dirtiness based on uploaded images
    Returns: 'clean' or 'dirty'
    """
    try:
        dirt_scores = []
        
        for img in images:
            if img is None:
                continue
                
            # Convert to HSV for better color analysis
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            
            # Calculate brightness (V channel mean)
            brightness = np.mean(hsv[:, :, 2])
            
            # Calculate saturation (S channel mean)
            saturation = np.mean(hsv[:, :, 1])
            
            # Detect edges (more edges might indicate dirt/grime)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 50, 150)
            edge_density = np.sum(edges) / (edges.shape[0] * edges.shape[1])
            
            # Calculate dirt score based on multiple factors
            # Lower brightness, higher edge density = dirtier
            dirt_score = (255 - brightness) * 0.6 + edge_density * 0.4
            dirt_scores.append(dirt_score)
            
            logger.info(f"Image analysis - Brightness: {brightness:.2f}, Edge density: {edge_density:.6f}, Dirt score: {dirt_score:.2f}")
        
        if not dirt_scores:
            return 'clean'  # Default if no valid images
        
        average_dirt_score = np.mean(dirt_scores)
        
        # Threshold for determining cleanliness
        # You can adjust this threshold based on testing
        dirt_threshold = 80.0
        
        result = 'dirty' if average_dirt_score > dirt_threshold else 'clean'
        logger.info(f"Final dirt analysis - Average score: {average_dirt_score:.2f}, Result: {result}")
        
        return result
        
    except Exception as e:
        logger.error(f"Error in dirtiness analysis: {e}")
        return 'clean'  # Default fallback

def analyze_condition(images):
    """
    Analyze car condition for damage/cracks
    Returns: 'X damaged areas - condition' format
    """
    try:
        total_damage_areas = 0
        
        for img in images:
            if img is None:
                continue
                
            # Convert to grayscale
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            
            # Apply Gaussian blur to reduce noise
            blurred = cv2.GaussianBlur(gray, (5, 5), 0)
            
            # Edge detection for cracks and scratches
            edges = cv2.Canny(blurred, 50, 150)
            
            # Morphological operations to connect broken edges
            kernel = np.ones((3, 3), np.uint8)
            edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
            
            # Find contours (potential damage areas)
            contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            # Filter contours based on area and aspect ratio
            damage_contours = []
            for contour in contours:
                area = cv2.contourArea(contour)
                if area > 100:  # Minimum area threshold
                    # Get bounding rectangle
                    x, y, w, h = cv2.boundingRect(contour)
                    aspect_ratio = w / float(h)
                    
                    # Check if it looks like potential damage (not too circular, reasonable size)
                    if 0.2 < aspect_ratio < 5.0 and area < 5000:
                        damage_contours.append(contour)
            
            # Count significant damage areas in this image
            damage_in_image = len(damage_contours)
            
            # Apply some filtering - if too many "damages" detected, it's probably noise
            if damage_in_image > 10:
                damage_in_image = min(damage_in_image // 3, 3)  # Reduce false positives
            
            total_damage_areas += damage_in_image
            
            logger.info(f"Image damage analysis - Found {damage_in_image} potential damage areas")
        
        # Limit maximum damage areas to reasonable number
        total_damage_areas = min(total_damage_areas, 8)
        
        # Determine condition based on damage count
        if total_damage_areas == 0:
            condition = "good condition"
        elif total_damage_areas <= 2:
            condition = "fair condition"
        else:
            condition = "poor condition"
        
        result = f"{total_damage_areas} damaged areas - {condition}"
        logger.info(f"Final condition analysis - Result: {result}")
        
        return result
        
    except Exception as e:
        logger.error(f"Error in condition analysis: {e}")
        return "0 damaged areas - good condition"  # Default fallback

@app.route('/')
def index():
    return "Car Assessment API is running!"

@app.route('/analyze', methods=['POST'])
def analyze_car():
    try:
        data = request.get_json()
        
        if not data or 'dirtiness_images' not in data or 'condition_images' not in data:
            return jsonify({'error': 'Missing image data'}), 400
        
        logger.info("Received analysis request")
        
        # Extract base64 images from request
        dirtiness_base64_images = data.get('dirtiness_images', [])
        condition_base64_images = data.get('condition_images', [])
        
        logger.info(f"Processing {len(dirtiness_base64_images)} dirtiness images and {len(condition_base64_images)} condition images")
        
        # Analyze dirtiness using SageMaker
        dirtiness_result = analyze_dirtiness(dirtiness_base64_images)
        
        # Analyze condition using Roboflow
        condition_result = analyze_condition(condition_base64_images)
        
        return jsonify({
            'dirtiness': dirtiness_result,
            'condition': condition_result,
            'status': 'success'
        })
        
    except Exception as e:
        logger.error(f"Error in analysis endpoint: {e}")
        return jsonify({
            'error': 'Analysis failed',
            'message': str(e)
        }), 500

@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({'status': 'healthy'}), 200

if __name__ == '__main__':
    print("Starting Car Assessment API...")
    print("Make sure you have the required dependencies installed:")
    print("pip install flask flask-cors opencv-python numpy pillow")
    print("\nAPI will be available at: http://localhost:5000")
    app.run(debug=True, host='0.0.0.0', port=5000)