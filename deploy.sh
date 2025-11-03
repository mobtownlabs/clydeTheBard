#!/bin/bash
set -e

# clydeTheBard AWS Deployment Script
# This script deploys the Discord bot to an AWS EC2 instance

echo "======================================"
echo "Clyde the Bard - AWS Deployment"
echo "======================================"

# Configuration
INSTANCE_TYPE="t3.micro"
REGION="us-east-1"
AMI_ID="ami-0bdd88bd06d16ba03"  # Amazon Linux 2023 in us-east-1
KEY_NAME="${KEY_NAME:-clyde-bot-key}"
SECURITY_GROUP_NAME="clyde-bot-sg"
INSTANCE_NAME="clyde-the-bard"

# Check if .env file exists
if [ ! -f ".env" ]; then
    echo "Error: .env file not found"
    echo "Please create a .env file with your API keys"
    echo "See .env.example for reference"
    exit 1
fi

# Source the .env file to get credentials
source .env

if [ -z "$DISCORD_BOT_TOKEN" ]; then
    echo "Error: DISCORD_BOT_TOKEN not set in .env file"
    exit 1
fi

if [ -z "$ANTHROPIC_API_KEY" ]; then
    echo "Error: ANTHROPIC_API_KEY not set in .env file"
    exit 1
fi

echo ""
echo "Step 1: Checking for existing security group..."
SG_ID=$(aws ec2 describe-security-groups \
    --region $REGION \
    --filters "Name=group-name,Values=$SECURITY_GROUP_NAME" \
    --query 'SecurityGroups[0].GroupId' \
    --output text 2>/dev/null || echo "None")

if [ "$SG_ID" == "None" ] || [ -z "$SG_ID" ]; then
    echo "Creating security group..."
    SG_ID=$(aws ec2 create-security-group \
        --region $REGION \
        --group-name $SECURITY_GROUP_NAME \
        --description "Security group for Clyde the Bard Discord bot" \
        --query 'GroupId' \
        --output text)

    echo "Adding SSH rule to security group..."
    aws ec2 authorize-security-group-ingress \
        --region $REGION \
        --group-id $SG_ID \
        --protocol tcp \
        --port 22 \
        --cidr 0.0.0.0/0

    echo "Security group created: $SG_ID"
else
    echo "Using existing security group: $SG_ID"
fi

echo ""
echo "Step 2: Checking for existing key pair..."
if ! aws ec2 describe-key-pairs --region $REGION --key-names $KEY_NAME &>/dev/null; then
    echo "Creating new key pair..."
    aws ec2 create-key-pair \
        --region $REGION \
        --key-name $KEY_NAME \
        --query 'KeyMaterial' \
        --output text > ${KEY_NAME}.pem
    chmod 400 ${KEY_NAME}.pem
    echo "Key pair created and saved to ${KEY_NAME}.pem"
    echo "IMPORTANT: Keep this file safe! You'll need it to SSH into your instance."
else
    echo "Key pair $KEY_NAME already exists"
    if [ ! -f "${KEY_NAME}.pem" ]; then
        echo "WARNING: Key file ${KEY_NAME}.pem not found locally."
        echo "You may need to use an existing key file or create a new key pair."
    fi
fi

echo ""
echo "Step 3: Creating EC2 instance..."

# Create user data script
USER_DATA=$(cat <<'EOF'
#!/bin/bash
set -e

# Update system
yum update -y

# Install Python 3.11 and dependencies
yum install -y python3.11 python3.11-pip git

# Create bot user
useradd -m -s /bin/bash clyde

# Create application directory
mkdir -p /opt/clydeTheBard
chown clyde:clyde /opt/clydeTheBard

echo "Instance initialized successfully" > /tmp/init-complete
EOF
)

INSTANCE_ID=$(aws ec2 run-instances \
    --region $REGION \
    --image-id $AMI_ID \
    --instance-type $INSTANCE_TYPE \
    --key-name $KEY_NAME \
    --security-group-ids $SG_ID \
    --user-data "$USER_DATA" \
    --block-device-mappings '[{"DeviceName":"/dev/xvda","Ebs":{"VolumeSize":20,"VolumeType":"gp3"}}]' \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$INSTANCE_NAME}]" \
    --query 'Instances[0].InstanceId' \
    --output text)

echo "Instance created: $INSTANCE_ID"
echo "Waiting for instance to be running..."

aws ec2 wait instance-running --region $REGION --instance-ids $INSTANCE_ID

PUBLIC_IP=$(aws ec2 describe-instances \
    --region $REGION \
    --instance-ids $INSTANCE_ID \
    --query 'Reservations[0].Instances[0].PublicIpAddress' \
    --output text)

echo "Instance is running at: $PUBLIC_IP"
echo ""
echo "Step 4: Waiting for instance initialization (60 seconds)..."
sleep 60

echo ""
echo "Step 5: Deploying application..."

# Create deployment tarball (excluding .git, .env will be created separately)
tar -czf /tmp/clyde-deploy.tar.gz \
    --exclude='.git' \
    --exclude='*.pem' \
    --exclude='.env' \
    --exclude='data' \
    --exclude='__pycache__' \
    ./*

echo "Copying files to server..."
scp -i ${KEY_NAME}.pem \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    /tmp/clyde-deploy.tar.gz ec2-user@${PUBLIC_IP}:/tmp/

echo "Setting up application on server..."
ssh -i ${KEY_NAME}.pem \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    ec2-user@${PUBLIC_IP} bash -s << ENDSSH
set -e

# Extract application
sudo tar -xzf /tmp/clyde-deploy.tar.gz -C /opt/clydeTheBard/
sudo chown -R clyde:clyde /opt/clydeTheBard

# Create .env file on server
sudo -u clyde tee /opt/clydeTheBard/.env > /dev/null <<'ENVEOF'
DISCORD_BOT_TOKEN=$DISCORD_BOT_TOKEN
ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY
MAX_HISTORY_MESSAGES=50
CLAUDE_MODEL=claude-3-5-sonnet-20241022
DATABASE_PATH=/opt/clydeTheBard/data/clyde.db
ENVEOF

# Install Python dependencies
cd /opt/clydeTheBard
sudo -u clyde python3.11 -m pip install --user -r requirements.txt

# Create systemd service
sudo tee /etc/systemd/system/clyde-bot.service > /dev/null <<'SERVICEEOF'
[Unit]
Description=Clyde the Bard Discord Bot
After=network.target

[Service]
Type=simple
User=clyde
WorkingDirectory=/opt/clydeTheBard
Environment="PATH=/home/clyde/.local/bin:/usr/local/bin:/usr/bin"
Environment="PYTHONUNBUFFERED=1"
ExecStart=/usr/bin/python3.11 -u /opt/clydeTheBard/bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
SERVICEEOF

# Enable and start service
sudo systemctl daemon-reload
sudo systemctl enable clyde-bot.service
sudo systemctl start clyde-bot.service

echo "Bot deployed and started successfully!"
ENDSSH

# Cleanup
rm /tmp/clyde-deploy.tar.gz

# Save instance info
echo "$INSTANCE_ID" > .instance_id
echo "$PUBLIC_IP" > .instance_ip

echo ""
echo "======================================"
echo "Deployment Complete!"
echo "======================================"
echo "Instance ID: $INSTANCE_ID"
echo "Public IP: $PUBLIC_IP"
echo "SSH Command: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP}"
echo ""
echo "Useful commands:"
echo "  Check status: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP} 'sudo systemctl status clyde-bot'"
echo "  View logs: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP} 'sudo journalctl -u clyde-bot -f'"
echo "  Restart bot: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP} 'sudo systemctl restart clyde-bot'"
echo ""
echo "To update the bot, use: ./update.sh"
