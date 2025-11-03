import cv2
import face_recognition
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient
import numpy as np
import datetime
import base64
import os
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

# ---------------- HELPER FUNCTION ----------------
def get_or_create_doctor(name: str):
    """Find or create a doctor record"""
    doctor = doctors.find_one({"name": name})
    if not doctor:
        new_doc = {"name": name, "waiting_count": 0}
        result = doctors.insert_one(new_doc)
        doctor = doctors.find_one({"_id": result.inserted_id})
    return doctor

def decode_base64_image(image_base64: str) -> Optional[np.ndarray]:
    """Decode base64 image and return numpy array"""
    try:
        # Remove data URL prefix if present
        if ',' in image_base64:
            header, encoded = image_base64.split(",", 1)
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

    if not doctor_name or not image_base64:
        return {"status": "error", "message": "Doctor name and image required"}

    doctor = get_or_create_doctor(doctor_name)

    # Decode base64 image
    frame = decode_base64_image(image_base64)
    if frame is None:
        return {"status": "error", "message": "Invalid image data"}

    # Extract face encoding
    face_encoding = get_face_encoding(frame)
    if face_encoding is None:
        return {"status": "error", "message": "No face found in image"}

    # Check if already registered
    existing_users = list(users.find({"doctorId": doctor["_id"], "status": "waiting"}))
    for user in existing_users:
        stored_enc = np.array(user["encoding"])
        try:
            match = face_recognition.compare_faces([stored_enc], face_encoding, tolerance=0.6)[0]
            if match:
                return {"status": "error", "message": "Face already registered for this doctor"}
        except Exception as e:
            print(f"Error comparing faces: {e}")
            continue

    # Insert new patient
    users.insert_one({
        "doctorId": doctor["_id"],
        "encoding": face_encoding.tolist(),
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

    # Decode base64 image
    frame = decode_base64_image(image_base64)
    if frame is None:
        return {"status": "error", "message": "Invalid image data"}

    # Extract face encoding
    face_encoding = get_face_encoding(frame)
    if face_encoding is None:
        return {"status": "error", "message": "No face found in image"}

    # Check if user exists in waiting list
    waiting_users = list(users.find({"doctorId": doctor["_id"], "status": "waiting"}))
    
    for user in waiting_users:
        stored_enc = np.array(user["encoding"])
        try:
            match = face_recognition.compare_faces([stored_enc], face_encoding, tolerance=0.6)[0]
            if match:
                # Delete user and update count
                users.delete_one({"_id": user["_id"]})
                doctors.update_one({"_id": doctor["_id"]}, {"$inc": {"waiting_count": -1}})
                updated = doctors.find_one({"_id": doctor["_id"]})
                return {
                    "status": "success",  # Changed from "verified" to "success"
                    "message": "Patient verified and removed from queue",
                    "doctorName": doctor_name,
                    "waiting_count": updated["waiting_count"]
                }
        except Exception as e:
            print(f"Error comparing faces: {e}")
            continue

    updated = doctors.find_one({"_id": doctor["_id"]})
    return {
        "status": "error",
        "message": "No matching face found in waiting list",
        "waiting_count": updated["waiting_count"]
    }


# ---------------- GET COUNT ----------------
@app.get("/count/{doctor_name}")
def get_count(doctor_name: str):
    """Get the current waiting count for a specific doctor"""
    doctor = get_or_create_doctor(doctor_name)
    return {"doctorName": doctor["name"], "waiting_count": doctor["waiting_count"]}


# ---------------- GET ALL WAITING PATIENTS ----------------
@app.get("/waiting/{doctor_name}")
def get_waiting_patients(doctor_name: str):
    """Get all waiting patients for a doctor"""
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
                "timestamp": patient["timestamp"].isoformat() if "timestamp" in patient else None
            }
            for patient in waiting_patients
        ]
    }


# ---------------- CLEAR ALL DATA ----------------
@app.delete("/clear/{doctor_name}")
def clear_doctor_data(doctor_name: str):
    """Clear all data for a doctor (for testing)"""
    doctor = doctors.find_one({"name": doctor_name})
    if not doctor:
        return {"status": "error", "message": "Doctor not found"}
    
    users.delete_many({"doctorId": doctor["_id"]})
    doctors.update_one({"_id": doctor["_id"]}, {"$set": {"waiting_count": 0}})
    
    return {"status": "success", "message": "All data cleared"}


# ---------------- ROOT TEST ----------------
@app.get("/")
def home():
    return {"message": "✅ Face Recognition Waiting Room API Running"}