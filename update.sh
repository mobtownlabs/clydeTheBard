#!/bin/bash
set -e

# Update script for Clyde the Bard

echo "======================================"
echo "Clyde the Bard - Update Script"
echo "======================================"

KEY_NAME="${KEY_NAME:-clyde-bot-key}"

# Check for instance info
if [ ! -f ".instance_ip" ]; then
    echo "Error: .instance_ip file not found"
    echo "Please run deploy.sh first or manually create .instance_ip with your server IP"
    exit 1
fi

PUBLIC_IP=$(cat .instance_ip)

echo "Updating bot on server: $PUBLIC_IP"
echo ""

# Create deployment tarball
echo "Creating deployment package..."
tar -czf /tmp/clyde-deploy.tar.gz \
    --exclude='.git' \
    --exclude='*.pem' \
    --exclude='.env' \
    --exclude='data' \
    --exclude='__pycache__' \
    --exclude='.instance_*' \
    ./*

echo "Copying files to server..."
scp -i ${KEY_NAME}.pem \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    /tmp/clyde-deploy.tar.gz ec2-user@${PUBLIC_IP}:/tmp/

echo "Updating application on server..."
ssh -i ${KEY_NAME}.pem \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    ec2-user@${PUBLIC_IP} << 'ENDSSH'
set -e

# Stop the bot
sudo systemctl stop clyde-bot.service

# Backup database
if [ -f /opt/clydeTheBard/data/clyde.db ]; then
    sudo -u clyde cp /opt/clydeTheBard/data/clyde.db /opt/clydeTheBard/data/clyde.db.backup
    echo "Database backed up"
fi

# Extract new version
sudo tar -xzf /tmp/clyde-deploy.tar.gz -C /opt/clydeTheBard/
sudo chown -R clyde:clyde /opt/clydeTheBard

# Update dependencies
cd /opt/clydeTheBard
sudo -u clyde python3.11 -m pip install --user -r requirements.txt

# Restart the bot
sudo systemctl start clyde-bot.service

echo "Bot updated and restarted successfully!"
ENDSSH

# Cleanup
rm /tmp/clyde-deploy.tar.gz

echo ""
echo "======================================"
echo "Update Complete!"
echo "======================================"
echo "Check bot status: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP} 'sudo systemctl status clyde-bot'"
echo "View logs: ssh -i ${KEY_NAME}.pem ec2-user@${PUBLIC_IP} 'sudo journalctl -u clyde-bot -f'"
