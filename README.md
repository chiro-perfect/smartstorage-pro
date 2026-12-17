# SmartStorage Pro

Application de bureau Windows pour consulter l’espace disque, prévisualiser le classement de fichiers et repérer les doublons dans un dossier choisi.

## Télécharger

Téléchargez **SmartStorage-Pro-Windows-x64.exe** depuis la [dernière version GitHub](https://github.com/chiro-perfect/smartstorage-pro/releases/latest/download/SmartStorage-Pro-Windows-x64.exe), puis lancez-le sous Windows 10 ou 11 (64 bits). C’est une application portable : Python n’est pas requis sur le PC qui l’utilise.

Windows peut afficher un avertissement SmartScreen, car le programme n’est pas signé avec un certificat commercial.

## Assistant local

L’assistant fonctionne hors ligne avec des commandes et suggestions intégrées ; ce n’est pas un modèle d’IA générative. Les demandes de recherche de doublons ouvrent le choix du dossier et lancent ensuite l’analyse. Les fichiers restent sur le PC.

## Sécurité des fichiers

- L’application n’analyse un dossier que lorsque l’utilisateur le choisit.
- Le tri présente un aperçu et demande confirmation ; les déplacements peuvent être annulés.
- Les doublons choisis sont envoyés à la corbeille Windows après confirmation.
- **Vider la corbeille est une suppression définitive**, avec une confirmation distincte.

## Développer et compiler

Prérequis : Python 3.11+ et Windows.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
.\build.ps1
```

Le binaire portable autonome est produit dans `dist\SmartStorage-Pro.exe`.
