cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.18"
  sha256 arm:   "e61ac9d6d6192137f34e7e6f52e85a8bce75dd35304cf1d7fd2a32447e41973e",
         intel: "9600fc79c54534dfc24429b502587d2e52ca1434a82d1f82999bec7e47befaed"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
