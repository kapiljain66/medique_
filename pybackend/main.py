import cv2
import face_recognition
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient
import numpy as np
import datetime
import base64
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional

# ---------------- FASTAPI SETUP ----------------
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------- DATABASE SETUP ----------------
client = MongoClient("mongodb://localhost:27017/")
db = client["waiting_room"]
users = db["users"]
doctors = db["doctors"]

# ---------------- EMAIL CONFIGURATION ----------------
# Updated to match the previous example's configuration
SMTP_SERVER = os.getenv('SMTP_SERVER', 'smtp.gmail.com')
SMTP_PORT = int(os.getenv('SMTP_PORT', 587))
EMAIL_USERNAME = os.getenv("EMAIL_USERNAME")  # Changed from EMAIL_USER
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")  # Changed from EMAIL_PASS

def send_email(to_email: str, subject: str, body: str):
    """Send email using SMTP - updated to match previous example"""
    try:
        # Create email message
        msg = MIMEMultipart()
        msg['From'] = EMAIL_USERNAME
        msg['To'] = to_email
        msg['Subject'] = subject
        
        # Add message body
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email using SMTP
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()  # Enable security
            server.login(EMAIL_USERNAME, EMAIL_PASSWORD)
            server.send_message(msg)
        
        print(f"✅ Email sent successfully to {to_email}")
        return True
        
    except smtplib.SMTPAuthenticationError:
        print(f"❌ SMTP authentication failed. Check your email credentials.")
        return False
    except smtplib.SMTPException as e:
        print(f"❌ SMTP error occurred: {str(e)}")
        return False
    except Exception as e:
        print(f"❌ Error sending email: {str(e)}")
        return False

# ---------------- HELPER FUNCTION ----------------
def get_or_create_doctor(name: str):
    """Find or create a doctor record"""
    doctor = doctors.find_one({"name": name})
    if not doctor:
        new_doc = {"name": name, "waiting_count": 0, "verified_count": 0}
        result = doctors.insert_one(new_doc)
        doctor = doctors.find_one({"_id": result.inserted_id})
    return doctor

def decode_base64_image(image_base64: str) -> Optional[np.ndarray]:
    """Decode base64 image and return numpy array"""
    try:
        if ',' in image_base64:
            _, encoded = image_base64.split(",", 1)
        else:
            encoded = image_base64
        
        image_data = base64.b64decode(encoded)
        np_arr = np.frombuffer(image_data, np.uint8)
        frame = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        return frame
    except Exception as e:
        print(f"Error decoding image: {e}")
        return None

def get_face_encoding(frame: np.ndarray):
    """Extract face encoding from image frame"""
    try:
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        encodings = face_recognition.face_encodings(rgb_frame)
        if encodings:
            return encodings[0]
        return None
    except Exception as e:
        print(f"Error extracting face encoding: {e}")
        return None

# ---------------- REGISTER USER ----------------
@app.post("/register/")
async def register_user(request: Request):
    """Register a patient using face recognition"""
    data = await request.json()
    doctor_name = data.get("doctorName")
    image_base64 = data.get("image")
    email = data.get("email")

    if not doctor_name or not image_base64 or not email:
        return {"status": "error", "message": "Doctor name, email & image required"}

    doctor = get_or_create_doctor(doctor_name)
    initial_waiting = doctor["waiting_count"]  # WAITING COUNT BEFORE REGISTRATION
    notify_at = initial_waiting            # Notification threshold

    frame = decode_base64_image(image_base64)
    if frame is None:
        return {"status": "error", "message": "Invalid image data"}

    face_encoding = get_face_encoding(frame)
    if face_encoding is None:
        return {"status": "error", "message": "No face found in image"}

    existing_users = list(users.find({"doctorId": doctor["_id"], "status": "waiting"}))
    for user in existing_users:
        stored_enc = np.array(user["encoding"])
        try:
            match = face_recognition.compare_faces([stored_enc], face_encoding, tolerance=0.6)[0]
            if match:
                return {"status": "error", "message": "Face already registered for this doctor"}
        except Exception:
            continue

    # INSERT new patient with new fields
    users.insert_one({
        "doctorId": doctor["_id"],
        "encoding": face_encoding.tolist(),
        "email": email,
        "initial_waiting": initial_waiting,
        "notify_at": notify_at,
        "status": "waiting",
        "timestamp": datetime.datetime.now()
    })

    doctors.update_one({"_id": doctor["_id"]}, {"$inc": {"waiting_count": 1}})
    updated = doctors.find_one({"_id": doctor["_id"]})

    return {
        "status": "success",
        "message": "Patient registered successfully",
        "doctorName": updated["name"],
        "waiting_count": updated["waiting_count"]
    }

# ---------------- VERIFY USER ----------------
@app.post("/verify/")
async def verify_user(request: Request):
    """Verify a patient (remove from waiting list if face matches)"""
    data = await request.json()
    doctor_name = data.get("doctorName")
    image_base64 = data.get("image")

    if not doctor_name or not image_base64:
        return {"status": "error", "message": "Doctor name and image required"}

    doctor = doctors.find_one({"name": doctor_name})
    if not doctor:
        return {"status": "error", "message": "Doctor not found"}

    frame = decode_base64_image(image_base64)
    if frame is None:
        return {"status": "error", "message": "Invalid image data"}

    face_encoding = get_face_encoding(frame)
    if face_encoding is None:
        return {"status": "error", "message": "No face found in image"}

    waiting_users = list(users.find({"doctorId": doctor["_id"], "status": "waiting"}))

    for user in waiting_users:
        stored_enc = np.array(user["encoding"])
        match = face_recognition.compare_faces([stored_enc], face_encoding, tolerance=0.6)[0]
        
        if match:
            users.delete_one({"_id": user["_id"]})
            doctors.update_one({"_id": doctor["_id"]}, {
                "$inc": {"waiting_count": -1, "verified_count": 1}
            })

            updated = doctors.find_one({"_id": doctor["_id"]})

            # ---------------- EMAIL TRIGGER LOGIC ----------------
            total_verified = updated["verified_count"]
            notify_users = list(users.find({
                "doctorId": doctor["_id"],
                "notify_at": total_verified,
                "status": "waiting"
            }))

            for n_user in notify_users:
                email_sent = send_email(
                    n_user["email"],
                    "Your Turn is Getting Closer!",
                    f"Hello! {doctor_name} has verified {total_verified} patients.\n"
                    "Please be prepared, your turn is coming soon."
                )
                
                if email_sent:
                    print(f"✅ Notification email sent to {n_user['email']}")
                else:
                    print(f"❌ Failed to send email to {n_user['email']}")

            return {
                "status": "success",
                "message": "Patient verified and removed from queue",
                "doctorName": doctor_name,
                "waiting_count": updated["waiting_count"]
            }

    updated = doctors.find_one({"_id": doctor["_id"]})
    return {
        "status": "error",
        "message": "No matching face found in waiting list",
        "waiting_count": updated["waiting_count"]
    }

# ---------------- OTHER ROUTES ----------------
@app.get("/count/{doctor_name}")
def get_count(doctor_name: str):
    doctor = get_or_create_doctor(doctor_name)
    return {"doctorName": doctor["name"], "waiting_count": doctor["waiting_count"]}

@app.get("/waiting/{doctor_name}")
def get_waiting_patients(doctor_name: str):
    doctor = doctors.find_one({"name": doctor_name})
    if not doctor:
        return {"status": "error", "message": "Doctor not found"}
    
    waiting_patients = list(users.find({"doctorId": doctor["_id"], "status": "waiting"}))
    
    return {
        "status": "success",
        "doctorName": doctor_name,
        "waiting_count": len(waiting_patients),
        "patients": [
            {
                "id": str(patient["_id"]),
                "email": patient.get("email"),
                "initial_waiting": patient.get("initial_waiting"),
                "notify_at": patient.get("notify_at"),
                "timestamp": patient.get("timestamp").isoformat() if "timestamp" in patient else None
            }
            for patient in waiting_patients
        ]
    }

@app.delete("/clear/{doctor_name}")
def clear_doctor_data(doctor_name: str):
    doctor = doctors.find_one({"name": doctor_name})
    if not doctor:
        return {"status": "error", "message": "Doctor not found"}
    
    users.delete_many({"doctorId": doctor["_id"]})
    doctors.update_one(
        {"_id": doctor["_id"]},
        {"$set": {"waiting_count": 0, "verified_count": 0}}
    )
    
    return {"status": "success", "message": "All data cleared"}

@app.get("/")
def home():
    return {"message": "✅ Face Recognition Waiting Room API Running with Email Alerts"}

# ---------------- TEST EMAIL ENDPOINT ----------------
@app.post("/test-email/")
async def test_email(request: Request):
    """Test endpoint to verify email functionality"""
    data = await request.json()
    to_email = data.get("to_email")
    subject = data.get("subject", "Test Email from Waiting Room System")
    body = data.get("body", "This is a test email from the waiting room system.")
    
    if not to_email:
        return {"status": "error", "message": "Recipient email required"}
    
    success = send_email(to_email, subject, body)
    
    if success:
        return {"status": "success", "message": "Test email sent successfully"}
    else:
        return {"status": "error", "message": "Failed to send test email"}