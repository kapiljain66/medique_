class EmailSender {
    constructor() {
        this.backendUrl = 'http://localhost:5000'; // Change this if your backend is hosted elsewhere
        this.form = document.getElementById('emailForm');
        this.alert = document.getElementById('alert');
        this.loading = document.getElementById('loading');
        this.submitBtn = document.getElementById('submitBtn');
        
        this.initializeEventListeners();
    }
    
    initializeEventListeners() {
        this.form.addEventListener('submit', (e) => {
            e.preventDefault();
            this.sendEmail();
        });
    }
    
    async sendEmail() {
        const formData = {
            sender_email: document.getElementById('senderEmail').value,
            recipient_email: document.getElementById('recipientEmail').value,
            subject: document.getElementById('subject').value,
            message: document.getElementById('message').value
        };
        
        // Validate form data
        if (!this.validateForm(formData)) {
            return;
        }
        
        this.showLoading(true);
        this.hideAlert();
        
        try {
            const response = await fetch(`${this.backendUrl}/send-email`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(formData)
            });
            
            const data = await response.json();
            
            if (response.ok) {
                this.showAlert('Email sent successfully!', 'success');
                this.form.reset();
            } else {
                this.showAlert(data.error || 'Failed to send email', 'error');
            }
        } catch (error) {
            console.error('Error:', error);
            this.showAlert('Network error: Could not connect to server', 'error');
        } finally {
            this.showLoading(false);
        }
    }
    
    validateForm(formData) {
        for (const [key, value] of Object.entries(formData)) {
            if (!value.trim()) {
                this.showAlert(`Please fill in the ${key.replace('_', ' ')}`, 'error');
                return false;
            }
        }
        
        // Basic email validation
        const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
        if (!emailRegex.test(formData.sender_email)) {
            this.showAlert('Please enter a valid sender email address', 'error');
            return false;
        }
        
        if (!emailRegex.test(formData.recipient_email)) {
            this.showAlert('Please enter a valid recipient email address', 'error');
            return false;
        }
        
        return true;
    }
    
    showAlert(message, type) {
        this.alert.textContent = message;
        this.alert.className = `alert ${type}`;
        this.alert.classList.remove('hidden');
        
        // Auto-hide success messages after 5 seconds
        if (type === 'success') {
            setTimeout(() => {
                this.hideAlert();
            }, 5000);
        }
    }
    
    hideAlert() {
        this.alert.classList.add('hidden');
    }
    
    showLoading(show) {
        if (show) {
            this.loading.classList.remove('hidden');
            this.submitBtn.disabled = true;
            this.submitBtn.textContent = 'Sending...';
        } else {
            this.loading.classList.add('hidden');
            this.submitBtn.disabled = false;
            this.submitBtn.textContent = 'Send Email';
        }
    }
}

// Initialize the application when the DOM is loaded
document.addEventListener('DOMContentLoaded', () => {
    new EmailSender();
});