# Update the current opencpn-libs submodule linkage and optionally commit it

if [[ "$#" -eq 1 && ( "$1" == "-h" || "$1" == "-help" ) ]]; then
    echo "Will update opencpn-libs current branch to latest version."
    echo "You will be prompted whether to commit the updated linkage."
    exit 0
fi

git submodule update --remote --merge opencpn-libs

echo
read -p "Commit updated opencpn-libs linkage? (y/N): " DO_COMMIT

if [[ "$DO_COMMIT" =~ ^[Yy]$ ]]; then
    git add opencpn-libs
    git commit -m "Update opencpn-libs submodule"

    echo
    echo "This will now need to be pushed to make it available to CircleCI builds in the cloud."

    read -p "Push to origin master? (y/N): " DO_PUSH

    if [[ "$DO_PUSH" =~ ^[Yy]$ ]]; then
        git push origin master
    else
        echo "Push skipped."
    fi
else
    echo "Commit skipped."
fi

# opencpn-libs linkage and files updated